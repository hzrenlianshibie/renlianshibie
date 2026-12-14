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
#include "app_display.h"
#include "app_config.h"
#include "app_queue.h"
#include "app_setup.h"
#include "app_trigger.h"
#include "esp_chip_info.h"
#include "esp_flash.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_psram.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "main";

/* 开机先把"这块板到底是不是 N16R8"打出来。
 * 到货第一天，这几行就能回答一半问题：Flash 是不是 16 MB、PSRAM 认没认到 8 MB。 */
static void log_hardware(void)
{
    esp_chip_info_t chip;
    esp_chip_info(&chip);

    uint32_t flash_bytes = 0;
    esp_flash_get_size(NULL, &flash_bytes);

    size_t psram = esp_psram_get_size();

    ESP_LOGI(TAG, "芯片: model=%d 核数=%d rev=%d.%d",
             (int)chip.model, chip.cores, chip.revision / 100, chip.revision % 100);
    ESP_LOGI(TAG, "Flash: %u MB（N16 应为 16）", (unsigned)(flash_bytes / (1024 * 1024)));
    ESP_LOGI(TAG, "PSRAM: %u KB（R8 应为 8192；0 说明没开或板子没有）",
             (unsigned)(psram / 1024));
    ESP_LOGI(TAG, "空闲内存: 内部 %u KB / PSRAM %u KB",
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_INTERNAL) / 1024),
             (unsigned)(heap_caps_get_free_size(MALLOC_CAP_SPIRAM) / 1024));
}

/* 把一次打卡结果送到屏上。屏没接时日志驱动会打到串口。 */
static void show_result(const recog_result_t *r)
{
    if (r->name[0] != '\0') {
        char line2[32];
        snprintf(line2, sizeof(line2), "%d ms", r->elapsed_ms);
        app_display_show(DISP_OK, r->name, line2);
    } else {
        app_display_show(DISP_UNKNOWN, "没认出来", "请靠近一点");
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

    log_hardware();
    app_display_init();            /* 失败不致命，只是没有屏可看 */
    app_display_show(DISP_BOOT, "正在连接", CONFIG_CAM_DEVICE_ID);

    /* 运行时配置：NVS 里有就用 NVS，没有就用 menuconfig 的默认值。
     * 之后改服务器地址不用重烧，手机打开 http://<板子IP>:8080 改。 */
    app_config_init();

    if (app_cam_init() != ESP_OK) {
        ESP_LOGE(TAG, "摄像头起不来。先看 docs/上板调试.md 的排错表，别急着改代码。");
        app_display_show(DISP_UNKNOWN, "摄像头异常", "查排线与引脚");
        return;
    }

    app_queue_init();

    if (app_trigger_init() != ESP_OK) {
        ESP_LOGW(TAG, "按键没配好，只剩视觉触发");
    }

    if (wifi_connect() != ESP_OK) {
        ESP_LOGE(TAG, "没网就什么都干不了（这是云端识别的代价），重启再试。");
        app_display_show(DISP_OFFLINE, "网络断开", "检查热点");
        return;
    }

    ESP_LOGI(TAG, "准备就绪。RSSI = %d dBm，等触发中...", wifi_rssi());
    app_display_show(DISP_WAIT, "可以打卡了", NULL);

    /* 连上网再开配置页，否则没有 IP 可访问 */
    app_setup_start();

    int ok = 0, fail = 0, skipped = 0, consecutive_err = 0;

    while (1) {
        /* 先补传积压。断网期间攒下来的帧在这里按顺序发出去。 */
        size_t qlen = 0;
        const uint8_t *qbuf = app_queue_head(&qlen);
        if (qbuf) {
            recog_result_t qr;
            if (upload_frame(qbuf, qlen, &qr) == ESP_OK) {
                app_queue_pop();
                ok++;
                consecutive_err = 0;
                ESP_LOGI(TAG, "补传成功，队列还剩 %d 帧", app_queue_len());
                show_result(&qr);
            } else {
                consecutive_err++;
                ESP_LOGW(TAG, "补传失败，队列还有 %d 帧", app_queue_len());
                vTaskDelay(pdMS_TO_TICKS(1000));
            }
        }

        trigger_src_t src = app_trigger_wait(CONFIG_CAM_TRIGGER_TIMEOUT_MS);

        if (src == TRIGGER_NONE) {
            /* 超时说明这段时间没人靠近。用来看设备是否还活着、信号有没有掉。 */
            ESP_LOGI(TAG, "空闲。RSSI = %d dBm，累计 成功 %d / 失败 %d / 待补传 %d",
                     wifi_rssi(), ok, fail, app_queue_len());
            continue;
        }

        app_display_show(DISP_WAIT, "识别中", app_trigger_name(src));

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
            /* 网络问题才有必要缓存；服务端回 code!=0 说明它收到了，不该重发 */
            app_queue_push(jpg, jpg_len);
            app_display_show(DISP_OFFLINE, "网络不稳", "已缓存，稍后补传");
        }
        free(jpg);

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
