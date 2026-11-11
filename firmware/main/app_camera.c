/* 摄像头初始化和取帧。
 *
 * AI-Thinker ESP32-CAM 的接线是固定的，不用改；换板子才需要动这里的宏。
 * 传感器可能是 OV2640 也可能是 GC2145（很多克隆板用后者），esp32-camera
 * 组件会自动识别，我们不用关心。
 */
#include "app.h"

#include "esp_camera.h"
#include "esp_log.h"

static const char *TAG = "cam";

/* AI-Thinker ESP32-CAM 引脚（标准接法） */
#define CAM_PIN_PWDN    32
#define CAM_PIN_RESET   -1
#define CAM_PIN_XCLK     0
#define CAM_PIN_SIOD    26
#define CAM_PIN_SIOC    27
#define CAM_PIN_D7      35
#define CAM_PIN_D6      34
#define CAM_PIN_D5      39
#define CAM_PIN_D4      36
#define CAM_PIN_D3      21
#define CAM_PIN_D2      19
#define CAM_PIN_D1      18
#define CAM_PIN_D0       5
#define CAM_PIN_VSYNC   25
#define CAM_PIN_HREF    23
#define CAM_PIN_PCLK    22

esp_err_t app_cam_init(void)
{
    camera_config_t cfg = {
        .pin_pwdn = CAM_PIN_PWDN,
        .pin_reset = CAM_PIN_RESET,
        .pin_xclk = CAM_PIN_XCLK,
        .pin_sccb_sda = CAM_PIN_SIOD,
        .pin_sccb_scl = CAM_PIN_SIOC,
        .pin_d7 = CAM_PIN_D7,
        .pin_d6 = CAM_PIN_D6,
        .pin_d5 = CAM_PIN_D5,
        .pin_d4 = CAM_PIN_D4,
        .pin_d3 = CAM_PIN_D3,
        .pin_d2 = CAM_PIN_D2,
        .pin_d1 = CAM_PIN_D1,
        .pin_d0 = CAM_PIN_D0,
        .pin_vsync = CAM_PIN_VSYNC,
        .pin_href = CAM_PIN_HREF,
        .pin_pclk = CAM_PIN_PCLK,

        .xclk_freq_hz = 20000000,
        .ledc_timer = LEDC_TIMER_0,
        .ledc_channel = LEDC_CHANNEL_0,

        .pixel_format = PIXFORMAT_JPEG,
        /* VGA 640×480 起步：上传约 30—60 KB。
         * 想更准可以换 FRAMESIZE_SVGA（800×600），代价是流量和延迟各涨一截。 */
        .frame_size = FRAMESIZE_VGA,
        .jpeg_quality = 12,
        .fb_count = 2,
        .fb_location = CAMERA_FB_IN_PSRAM,
        .grab_mode = CAMERA_GRAB_LATEST,
    };

    esp_err_t err = esp_camera_init(&cfg);
    if (err != ESP_OK) {
        ESP_LOGE(TAG, "摄像头初始化失败: %s（查排线、查 PSRAM 是否开了 4MB）", esp_err_to_name(err));
        return err;
    }

    sensor_t *s = esp_camera_sensor_get();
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
    return ESP_OK;
}

void app_cam_release(cam_frame_t *f)
{
    if (f && f->fb) {
        esp_camera_fb_return((camera_fb_t *)f->fb);
        f->fb = NULL;
        f->buf = NULL;
        f->len = 0;
    }
}
