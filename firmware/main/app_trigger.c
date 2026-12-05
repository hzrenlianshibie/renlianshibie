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
#define PIX_DIFF 30        /* 单格亮度差超过它才算"变了" */

static uint8_t s_prev[GRID_N];
static bool    s_has_prev = false;
static bool    s_button_ready = false;
static volatile bool s_button_irq = false;   /* 中断里置位，主循环取走 */

const char *app_trigger_name(trigger_src_t src)
{
    switch (src) {
    case TRIGGER_MOTION: return "视觉";
    case TRIGGER_BUTTON: return "按键";
    default:             return "无";
    }
}

#if CONFIG_CAM_TRIGGER_BUTTON
/* 中断里只做一件事：置个标志。别在里面打印、别延时。 */
static void IRAM_ATTR button_isr(void *arg)
{
    (void)arg;
    s_button_irq = true;
}
#endif

esp_err_t app_trigger_init(void)
{
#if CONFIG_CAM_TRIGGER_BUTTON
    gpio_config_t io = {
        .pin_bit_mask = 1ULL << BOARD_BUTTON_GPIO,
        .mode = GPIO_MODE_INPUT,
        .pull_up_en = GPIO_PULLUP_ENABLE,
        .pull_down_en = GPIO_PULLDOWN_DISABLE,
        /* 下降沿中断：按下的那一下就被记住，不靠轮询去撞 */
        .intr_type = GPIO_INTR_NEGEDGE,
    };
    esp_err_t err = gpio_config(&io);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "按键 GPIO%d 配置失败: %s", BOARD_BUTTON_GPIO, esp_err_to_name(err));
        return err;
    }
    s_button_ready = true;

    /* 装中断服务。已经装过就别重复装（会返回 ESP_ERR_INVALID_STATE）。 */
    esp_err_t isr = gpio_install_isr_service(0);
    if (isr != ESP_OK && isr != ESP_ERR_INVALID_STATE) {
        ESP_LOGW(TAG, "装中断服务失败: %s，退回轮询", esp_err_to_name(isr));
    }
    gpio_isr_handler_add(BOARD_BUTTON_GPIO, button_isr, NULL);

    ESP_LOGI(TAG, "按键就绪（GPIO%d，下降沿中断，短按也能抓到）", BOARD_BUTTON_GPIO);
#endif
    s_has_prev = false;
    return ESP_OK;
}

/* 把一个格子对应位置的像素值取出来，并减掉整帧平均值。
 *
 * 为什么要减平均值：GC2145 的自动曝光明暗来回摆，整帧一起变亮变暗时，
 * 逐格差值会全部超阈值，判成"有人"——实测就是每 5 秒误触发一次、画面变化 70%。
 * 减掉均值之后，只剩"局部结构变化"，整帧变亮就不再误判。 */
static void grid_of(const cam_frame_t *f, uint8_t *out)
{
    if (!f->buf || f->width <= 0 || f->height <= 0) {
        return;
    }
    /* RGB565 每像素 2 字节，取高字节近似亮度（里面含 G 的高位），足够做帧差 */
    const int stride = f->rgb565 ? 2 : 1;
    const int off = f->rgb565 ? 1 : 0;

    int sum = 0;
    uint8_t raw[GRID_N];

    /* 每格取 3×3 个点求平均。
     * 单点采样在暗光下会被传感器噪声带偏——实测整帧有七成格子差值超过 25，
     * 全是噪声，不是有人。九点平均能把噪声压掉大约三倍。 */
    const int step_x = f->width / GRID_W / 4;
    const int step_y = f->height / GRID_H / 4;

    for (int gy = 0; gy < GRID_H; gy++) {
        int y0 = (gy * f->height + f->height / 2) / GRID_H;
        if (y0 >= f->height) {
            y0 = f->height - 1;
        }
        for (int gx = 0; gx < GRID_W; gx++) {
            int x0 = (gx * f->width + f->width / 2) / GRID_W;
            if (x0 >= f->width) {
                x0 = f->width - 1;
            }

            int acc = 0;
            for (int dy = -1; dy <= 1; dy++) {
                int y = y0 + dy * step_y;
                if (y < 0) y = 0;
                if (y >= f->height) y = f->height - 1;
                const uint8_t *row = f->buf + (size_t)y * f->width * stride;
                for (int dx = -1; dx <= 1; dx++) {
                    int x = x0 + dx * step_x;
                    if (x < 0) x = 0;
                    if (x >= f->width) x = f->width - 1;
                    acc += row[x * stride + off];
                }
            }

            uint8_t v = (uint8_t)(acc / 9);
            raw[gy * GRID_W + gx] = v;
            sum += v;
        }
    }

    int mean = sum / GRID_N;
    for (int i = 0; i < GRID_N; i++) {
        int v = (int)raw[i] - mean + 128;
        out[i] = (uint8_t)(v < 0 ? 0 : (v > 255 ? 255 : v));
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
    /* 主路径：中断已经记下来了。短按 50 ms 也能抓到，不用靠轮询去撞。 */
    if (s_button_irq) {
        s_button_irq = false;
        return true;
    }
    /* 兜底：万一中断没装上，退回读电平（这时快速点按可能漏，但比完全没有强） */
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
    int last_level = gpio_get_level(BOARD_BUTTON_GPIO);

    for (;;) {
        /* 引脚电平一变就记一笔。这样不管什么时候按，日志里都能看到，
         * 不用去卡"正好在这 40 秒里按"——之前就是这么反复错过的。 */
        int level = gpio_get_level(BOARD_BUTTON_GPIO);
        if (level != last_level) {
            ESP_LOGW(TAG, "按键 GPIO%d 电平 %d → %d", BOARD_BUTTON_GPIO, last_level, level);
            last_level = level;
        }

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
