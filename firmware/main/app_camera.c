/* 摄像头初始化和取帧。
 *
 * 引脚全在 board_config.h 里，换板子只改那一个文件。
 * 传感器可能是 OV2640 也可能是 GC2145（很多克隆板用后者），esp32-camera
 * 组件会自动识别，我们不用关心。
 */
#include "app.h"

#include "board_config.h"

#include "esp_camera.h"
#include "esp_log.h"
#include "img_converters.h"   /* frame2jpg：灰度帧 → JPEG */

static const char *TAG = "cam";

esp_err_t app_cam_init(void)
{
    camera_config_t cfg = {
        .pin_pwdn = BOARD_CAM_PIN_PWDN,
        .pin_reset = BOARD_CAM_PIN_RESET,
        .pin_xclk = BOARD_CAM_PIN_XCLK,
        .pin_sccb_sda = BOARD_CAM_PIN_SIOD,
        .pin_sccb_scl = BOARD_CAM_PIN_SIOC,
        .pin_d7 = BOARD_CAM_PIN_D7,
        .pin_d6 = BOARD_CAM_PIN_D6,
        .pin_d5 = BOARD_CAM_PIN_D5,
        .pin_d4 = BOARD_CAM_PIN_D4,
        .pin_d3 = BOARD_CAM_PIN_D3,
        .pin_d2 = BOARD_CAM_PIN_D2,
        .pin_d1 = BOARD_CAM_PIN_D1,
        .pin_d0 = BOARD_CAM_PIN_D0,
        .pin_vsync = BOARD_CAM_PIN_VSYNC,
        .pin_href = BOARD_CAM_PIN_HREF,
        .pin_pclk = BOARD_CAM_PIN_PCLK,

        .xclk_freq_hz = 20000000,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,

        /* 用 RGB565 而不是 JPEG：GC2145（0x2145）没有 JPEG 编码器，
         * 驱动里只有 RGB565 和 YUV422 两种格式可选；
         * OV2640 两种都行，这里统一用 RGB565，上传前再用 frame2jpg 压成 JPEG。
         * VGA RGB565 一帧 600 KB，2 个缓冲占 PSRAM 1.2 MB，8 MB 够用。 */
        .pixel_format = PIXFORMAT_RGB565,
        .frame_size = FRAMESIZE_VGA,
        .jpeg_quality = 12,
        .fb_count = 2,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_LATEST,
    };

    esp_err_t err = esp_camera_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "摄像头初始化失败: %s（查排线、查 PSRAM 八线模式、对一遍 board_config.h 的引脚）", esp_err_to_name(err));
        return err;
    }

    sensor_t *s = esp_camera_sensor_get();

    /* 诊断结论（2026-11-22 实测）：SCCB 读写正常，抓到的 JPEG 结构完整
     * （APP0/DQT/SOF0/DHT/SOS 齐全、640x480 三分量），说明八根数据线、PCLK、HREF、VSYNC 都对。
     * 但画面是固定彩色竖条纹，换 QVGA、改 XCLK、开关彩条都一样——
     * 指向模组自身（供电 / 排线接触 / 传感器），不是引脚，也不是这一层代码。
     * 想复现诊断：把 set_colorbar 的参数改成 1，抓一帧看彩条会不会变成干净的八条。 */
    s->set_colorbar(s, 0);

    ESP_LOGI(TAG, "摄像头就绪，传感器 PID=0x%04x", s->id.PID);
    /* PID 0x2640 = OV2640，0x2145 = GC2145。两个都正常，别被型号吓到。 */
    return ESP_OK;
}

esp_err_t app_cam_capture(cam_frame_t *out)
{
    if (out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    camera_fb_t *fb = esp_camera_fb_get();
    if (fb == NULL) {
        ESP_LOGE(TAG, "取帧失败（内存不够或摄像头没就绪）");
        return ESP_FAIL;
    }
    out->fb = fb;
    out->buf = fb->buf;
    out->len = fb->len;
    out->width = fb->width;
    out->height = fb->height;
    out->rgb565 = (fb->format == PIXFORMAT_RGB565);
    return ESP_OK;
}

esp_err_t app_cam_jpeg(cam_frame_t *f, uint8_t quality, uint8_t **out, size_t *out_len)
{
    if (!f || !f->fb || !out || !out_len) {
        return ESP_ERR_INVALID_ARG;
    }
    if (!frame2jpg((camera_fb_t *)f->fb, quality, out, out_len)) {
        ESP_LOGE(TAG, "JPEG 编码失败（PSRAM 不够？）");
        return ESP_FAIL;
    }
    return ESP_OK;
}

void app_cam_release(cam_frame_t *f)
{
    if (f && f->fb) {
        esp_camera_fb_return((camera_fb_t *)f->fb);
        f->fb = NULL;
        f->buf = NULL;
        f->len = 0;
        f->width = f->height = 0;
    }
}
