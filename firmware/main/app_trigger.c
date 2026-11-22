/* 视觉触发 + 按键兜底。
 *
 * 做法很土但很省：把一帧灰度图抽成 40×30 的小格子（每格一个亮度值），
 * 和上一帧比，变了多少格。超过阈值就认为"有人靠近"。
 *
 * 为什么不用人脸检测模型：板子上跑模型要占几百 KB Flash 和几十毫秒，
 * 而"有没有人"这件事，帧差就够。是不是本人、脸够不够大，服务端判断更准。
 *
 * 已知局限（诚实写在这）：
 *   · 人站着完全不动，帧差会归零 → 由 app_trigger_reset + 按键兜底
 *   · 光线突变（开灯、日落）会误触发 → 阈值可调，误触发也只是多传一张图
 *   · 相机晃动（桌子被撞）会误触发 → 固定安装可解
 */
#include "app_trigger.h"

#include "app.h"
#include "board_config.h"
#include "driver/gpio.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "sdkconfig.h"

static const char *TAG = "trigger";

#define GRID_W 40
#define GRID_H 30
#define GRID_N (GRID_W * GRID_H)
#define PIX_DIFF 25        /* 单格亮度差超过它才算"变了" */

static uint8_t s_prev[GRID_N];
static bool    s_has_prev = false;
static bool    s_button_ready = false;

const char *app_trigger_name(trigger_src_t src)
{
    switch (src) {
    case TRIGGER_MOTION: return "视觉";
    case TRIGGER_BUTTON: return "按键";
    default:             return "无";
    }
}

esp_err_t app_trigger_init(void)
{
#if CONFIG_CAM_TRIGGER_BUTTON
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << BOARD_BUTTON_GPIO,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        .intr_type = GPIO_INTR_DISABLE,
    };
    esp_err_t err = gpio_config(&io);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "按键 GPIO%d 配置失败: %s", BOARD_BUTTON_GPIO, esp_err_to_name(err));
        return err;
    }
    s_button_ready = true;
    ESP_LOGI(TAG, "按键就绪（GPIO%d，低电平有效）", BOARD_BUTTON_GPIO);
#endif
    s_has_prev = false;
    return ESP_OK;
}

/* 把一个格子对应位置的像素值取出来。不取平均，取中心点——够用，还快。 */
static void grid_of(const cam_frame_t *f, uint8_t *out)
{
    if (!f->buf || f->width <= 0 || f->height <= 0) {
        return;
    }
    /* RGB565 每像素 2 字节，取高字节近似亮度（里面含 G 的高位），足够做帧差 */
    const int stride = f->rgb565 ? 2 : 1;
    const int off = f->rgb565 ? 1 : 0;

    for (int gy = 0; gy < GRID_H; gy++) {
        int y = (gy * f->height + f->height / 2) / GRID_H;
        if (y >= f->height) {
            y = f->height - 1;
        }
        const uint8_t *row = f->buf + (size_t)y * f->width * stride;
        for (int gx = 0; gx < GRID_W; gx++) {
            int x = (gx * f->width + f->width / 2) / GRID_W;
            if (x >= f->width) {
                x = f->width - 1;
            }
            out[gy * GRID_W + gx] = row[x * stride + off];
        }
    }
}

/* 返回变化格子所占百分比（0—100）。 */
static int diff_percent(const uint8_t *cur)
{
    int changed = 0;
    for (int i = 0; i < GRID_N; i++) {
        int d = (int)cur[i] - (int)s_prev[i];
        if (d < 0) {
            d = -d;
        }
        if (d > PIX_DIFF) {
            changed++;
        }
    }
    return changed * 100 / GRID_N;
}

static bool button_pressed(void)
{
    if (!s_button_ready) {
        return false;
    }
    if (gpio_get_level(BOARD_BUTTON_GPIO) != 0) {
        return false;
    }
    vTaskDelay(pdMS_TO_TICKS(30));      /* 消抖：30 ms 后还是低才算按下 */
    return gpio_get_level(BOARD_BUTTON_GPIO) == 0;
}

void app_trigger_reset(void)
{
    s_has_prev = false;
}

trigger_src_t app_trigger_wait(uint32_t timeout_ms)
{
    uint8_t cur[GRID_N];
    TickType_t start = xTaskGetTickCount();

    for (;;) {
        if (button_pressed()) {
            ESP_LOGI(TAG, "按键触发");
            return TRIGGER_BUTTON;
        }

#if CONFIG_CAM_TRIGGER_MOTION
        cam_frame_t f;
        if (app_cam_capture(&f) == ESP_OK) {
            int pct = 0;
            grid_of(&f, cur);
            if (s_has_prev) {
                pct = diff_percent(cur);
            }
            app_cam_release(&f);

            if (s_has_prev && pct >= CONFIG_CAM_MOTION_RATIO) {
                ESP_LOGI(TAG, "画面变化 %d%%，判为有人", pct);
                return TRIGGER_MOTION;
            }
            for (int i = 0; i < GRID_N; i++) {
                s_prev[i] = cur[i];
            }
            s_has_prev = true;
        }
#endif

        if (timeout_ms > 0 &&
            (xTaskGetTickCount() - start) >= pdMS_TO_TICKS(timeout_ms)) {
            return TRIGGER_NONE;
        }
        vTaskDelay(pdMS_TO_TICKS(CONFIG_CAM_POLL_MS));
    }
}
