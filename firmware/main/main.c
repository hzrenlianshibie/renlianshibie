/* 人脸考勤机 v0 · 固件骨架
 *
 * 现在做四件事：开机 → 连 WiFi → 每 5 秒拍一帧 → 传给云端识别 → 打印结果。
 *
 * 还没做的（按日程往后排）：
 *   · PIR 触发（现在是定时拍，浪费流量也浪费电）
 *   · OLED 显示姓名与结果
 *   · 蜂鸣器 / 补光灯 / 状态灯
 *   · 失败重试与离线队列
 *   · HTTPS（上公网必须，现在是明文 HTTP）
 *
 * 编译：idf.py set-target esp32 && idf.py build
 * 烧录：idf.py -p COM3 flash monitor
 */
#include <stdio.h>
#include <string.h>

#include "app.h"
#include "esp_log.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "main";

#define CAPTURE_INTERVAL_MS 5000

void app_main(void)
{
    ESP_LOGI(TAG, "===== 人脸考勤机 v0 启动 =====");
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

    if (wifi_connect() != ESP_OK) {
        ESP_LOGE(TAG, "没网就什么都干不了（这是云端识别的代价），重启再试。");
        return;
    }

    ESP_LOGI(TAG, "准备就绪，开始循环。RSSI = %d dBm", wifi_rssi());

    int ok = 0, fail = 0, consecutive_err = 0;

    while (1) {
        cam_frame_t f;
        if (app_cam_capture(&f) != ESP_OK) {
            vTaskDelay(pdMS_TO_TICKS(1000));
            continue;
        }

        ESP_LOGI(TAG, "拍到一帧 %u 字节，上传中...", (unsigned)f.len);

        recog_result_t r;
        esp_err_t up = upload_frame(f.buf, f.len, &r);

        if (up == ESP_OK && r.code == 0 && r.name[0] != '\0') {
            ok++;
            consecutive_err = 0;
            /* 这里以后换成 OLED 显示 + 蜂鸣器“滴”一声 */
            ESP_LOGI(TAG, "认得：%s（工号 %d，分数 %.1f，%d ms）",
                     r.name, r.member_id, r.similarity, r.elapsed_ms);
        } else if (up == ESP_OK) {
            fail++;
            consecutive_err = 0;
            /* 这里以后换成屏上提示“请靠近一点 / 请重试” */
            ESP_LOGW(TAG, "没认出（code=%d，%d ms）", r.code, r.elapsed_ms);
        } else {
            fail++;
            consecutive_err++;
            ESP_LOGE(TAG, "上传失败，连续 %d 次", consecutive_err);
        }

        app_cam_release(&f);
        ESP_LOGI(TAG, "累计：成功 %d / 失败 %d", ok, fail);

        /* 连续失败 5 次大概率是网络掉了，重连一次 */
        if (consecutive_err >= 5) {
            ESP_LOGW(TAG, "连续失败，尝试重连 WiFi");
            wifi_connect();
            consecutive_err = 0;
        }

        vTaskDelay(pdMS_TO_TICKS(CAPTURE_INTERVAL_MS));
    }
}
