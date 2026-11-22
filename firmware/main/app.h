#pragma once
/* 考勤机固件公共声明。三个模块：摄像头、WiFi、上传。 */

#include "esp_err.h"
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

/* ---------- 摄像头 ---------- */

/* 一帧图像。fb 是驱动内部句柄，别自己解引用，用完交给 app_cam_release。 */
typedef struct {
    void    *fb;
    uint8_t *buf;
    size_t   len;
    int      width;
    int      height;
    bool     rgb565;     /* true：每像素 2 字节，亮度取高字节；false：每像素 1 字节灰度 */
} cam_frame_t;

esp_err_t app_cam_init(void);
/* 取一帧。成功返回 ESP_OK，用完必须 app_cam_release，否则很快没内存。 */
esp_err_t app_cam_capture(cam_frame_t *out);

/* 把一帧转成 JPEG（摄像头工作在灰度模式下，上传前才编码）。
 * 成功时 *out 指向 PSRAM，调用方负责 free()。 */
esp_err_t app_cam_jpeg(cam_frame_t *f, uint8_t quality, uint8_t **out, size_t *out_len);

void app_cam_release(cam_frame_t *f);

/* ---------- WiFi ---------- */
/* 阻塞直到连上，最多等 30 秒。返回 ESP_OK 表示有 IP。 */
esp_err_t wifi_connect(void);
int wifi_rssi(void);

/* ---------- 上传 ---------- */
typedef struct {
    int   code;             /* 0 = 认得人；非 0 见 docs/api.md */
    int   member_id;
    char  name[32];
    float similarity;
    int   http_status;
    int   elapsed_ms;
} recog_result_t;

/* 把一帧 JPEG 发给云端。返回 ESP_OK 表示网络层成功（不代表认出了人）。 */
esp_err_t upload_frame(const uint8_t *jpeg, size_t len, recog_result_t *out);

#ifdef __cplusplus
}
#endif
