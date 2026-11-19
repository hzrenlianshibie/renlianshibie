/* 人脸考勤机 · 固件主循环
 *
 * 流程：开机 → 连 WiFi → 等触发（视觉检测 / 按键）→ 拍一帧 → 编码 JPEG
 *      → 传给云端识别 → 打印结果 → 冷却几秒 → 继续等。
 *
 * 和上一版的区别：以前是每 5 秒盲拍一张（浪费流量，路人也会被拍），
 * 现在只有"有动静"或"有人按键"才拍。这是 11/16 会上定的触发方式。
 *
 * 还没做的（按日程往后排）：
 *   · 屏幕显示姓名与结果（等板子到货看它自带什么屏）
 *   · 失败重试与离线队列
 *   · HTTPS（上公网必须，现在是明文 HTTP）
 *
 * 编译：firmware\build.cmd
 * 烧录：firmware\build.cmd -p COM3 flash monitor
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "app.h"
#include "app_trigger.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "main";

/* 把一次打卡结果打出来。屏驱动接上以后，这里换成屏上显示。 */
static void show_result(const recog_result_t *r)
{
    if (r->name[0] != '\0') {
        ESP_LOGI(TAG, "认得：%s（工号 %d，分数 %.1f，%d ms）",
                 r->name, r->member_id, r->similarity, r->elapsed_ms);
    } else {
        ESP_LOGW(TAG, "没认出（code=%d，%d ms）", r->code, r->elapsed_ms);
    }
}

void app_main(void)
{
    ESP_LOGI(TAG, "===== 人脸考勤机 v1 启动 =====");
    ESP_LOGI(TAG, "设备编号: %s", CONFIG_CAM_DEVICE_ID);
    ESP_LOGI(TAG, "上传地址: %s", CONFIG_CAM_SERVER_URL);

    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        ESP_ERROR_CHECK(nvs_flash_erase());
        err = nvs_flash_init();
    }
    ESP_ERROR_CHECK(err);

    if (app_cam_init() != ESP_OK) {
        ESP_LOGE(TAG, "摄像头起不来，先解决硬件问题。程序停在这里，方便看日志。");
        return;
    }

    if (app_trigger_init() != ESP_OK) {
        ESP_LOGW(TAG, "按键没配好，只剩视觉触发");
    }

    if (wifi_connect() != ESP_OK) {
        ESP_LOGE(TAG, "没网就什么都干不了（这是云端识别的代价），重启再试。");
        return;
    }

    ESP_LOGI(TAG, "准备就绪。RSSI = %d dBm，等触发中...", wifi_rssi());

    int ok = 0, fail = 0, skipped = 0, consecutive_err = 0;

    while (1) {
        trigger_src_t src = app_trigger_wait(CONFIG_CAM_TRIGGER_TIMEOUT_MS);

        if (src == TRIGGER_NONE) {
            /* 超时说明这段时间没人靠近。用来看设备是否还活着、信号有没有掉。 */
            ESP_LOGI(TAG, "空闲。RSSI = %d dBm，累计 成功 %d / 失败 %d",
                     wifi_rssi(), ok, fail);
            continue;
        }

        cam_frame_t f;
        if (app_cam_capture(&f) != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }

        uint8_t *jpg = NULL;
        size_t   jpg_len = 0;
        esp_err_t enc = app_cam_jpeg(&f, CONFIG_CAM_JPEG_QUALITY, &jpg, &jpg_len);
        app_cam_release(&f);

        if (enc != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(500));
            continue;
        }

        ESP_LOGI(TAG, "触发源：%s，上传 %u 字节", app_trigger_name(src), (unsigned)jpg_len);

        recog_result_t r;
        esp_err_t up = upload_frame(jpg, jpg_len, &r);
        free(jpg);

        if (up == ESP_OK && r.code == 0) {
            show_result(&r);
            if (r.name[0] != '\0') {
                ok++;
            } else {
                skipped++;      /* 拍到人了但没认出来：正常情况，不算失败 */
            }
            consecutive_err = 0;
        } else if (up != ESP_OK) {
            fail++;
            consecutive_err++;
            ESP_LOGE(TAG, "上传失败，连续 %d 次", consecutive_err);
        }

        /* 重置差分基线：不重置的话，下一个人来的时候画面早就"稳定"了，触发不了 */
        app_trigger_reset();

        if (consecutive_err >= 5) {
            ESP_LOGW(TAG, "连续失败，尝试重连 WiFi");
            wifi_connect();
            consecutive_err = 0;
        }

        /* 冷却：防止同一个人站着不动被反复拍 */
        vTaskDelay(pdMS_TO_TICKS(CONFIG_CAM_COOLDOWN_MS));
    }
}
