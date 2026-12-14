/* 把一帧 JPEG 用 multipart/form-data POST 给云端，解析回包。
 *
 * 报文格式见 docs/api.md §recognize：
 *   image     一帧 JPEG
 *   device_id 设备编号
 * 回包：{"code":0,"data":{"name":"张三","member_id":3,"similarity":92.4}}
 *
 * HTTP 和 HTTPS 都支持：地址写 https:// 就自动挂证书包（esp_crt_bundle），
 * 写 http:// 就走明文。证书包打进了固件（约 64 KB Flash），换服务器不用重新烧证书，
 * 但用自签名证书的服务器认不了——那种情况要手动塞根证书。
 */
#include "app.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "app_config.h"
#include "esp_crt_bundle.h"
#include "esp_http_client.h"
#include "esp_log.h"
#include "esp_timer.h"
#include "sdkconfig.h"

static const char *TAG = "upload";
static const char *BOUNDARY = "----esp32camv0";


/* 极简字段提取。
 * IDF 6.x 里没有 cJSON 组件了，为一个固定格式的回包引外部依赖不划算。
 * 只认这四种：整数字段、浮点字段、字符串字段。
 * 注意：这不是通用 JSON 解析器，回包里出现同名嵌套键会取错——我们的协议不会有。 */
static const char *find_key(const char *json, const char *key)
{
    char pat[48];
    snprintf(pat, sizeof(pat), "\"%s\"", key);
    const char *p = strstr(json, pat);
    if (p == NULL) {
        return NULL;
    }
    p += strlen(pat);
    while (*p && (*p == ':' || *p == ' ' || *p == '\t')) {
        p++;
    }
    return p;
}

static int json_int(const char *json, const char *key, int def)
{
    const char *p = find_key(json, key);
    return p ? atoi(p) : def;
}

static float json_float(const char *json, const char *key, float def)
{
    const char *p = find_key(json, key);
    return p ? (float)atof(p) : def;
}

static void json_str(const char *json, const char *key, char *out, size_t n)
{
    out[0] = '\0';
    const char *p = find_key(json, key);
    if (p == NULL || *p != '"') {
        return;
    }
    p++;
    size_t i = 0;
    while (*p && *p != '"' && i + 1 < n) {
        out[i++] = *p++;
    }
    out[i] = '\0';
}

esp_err_t upload_frame(const uint8_t *jpeg, size_t len, recog_result_t *out)
{
    if (jpeg == NULL || len == 0 || out == NULL) {
        return ESP_ERR_INVALID_ARG;
    }
    memset(out, 0, sizeof(*out));

    /* 头尾分两段写，避免为了拼一整个 multipart 再多拷贝 60 KB */
    char head[320];
    int head_len = snprintf(head, sizeof(head),
        "--%s\r\n"
        "Content-Disposition: form-data; name=\"device_id\"\r\n\r\n"
        "%s\r\n"
        "--%s\r\n"
        "Content-Disposition: form-data; name=\"image\"; filename=\"frame.jpg\"\r\n"
        "Content-Type: image/jpeg\r\n\r\n",
        BOUNDARY, CONFIG_CAM_DEVICE_ID, BOUNDARY);

    char tail[64];
    int tail_len = snprintf(tail, sizeof(tail), "\r\n--%s--\r\n", BOUNDARY);

    char content_type[80];
    snprintf(content_type, sizeof(content_type),
             "multipart/form-data; boundary=%s", BOUNDARY);

    esp_http_client_config_t cfg = {
        .url = app_config_url(),
        .method = HTTP_METHOD_POST,
        .timeout_ms = 5000,
        .buffer_size = 2048,
        /* 只有 https:// 才挂证书包；http:// 传 NULL，少一次没必要的校验 */
        .crt_bundle_attach = (strncmp(app_config_url(), "https://", 8) == 0)
                             ? esp_crt_bundle_attach : NULL,
    };

    esp_http_client_handle_t client = esp_http_client_init(&cfg);
    if (client == NULL) {
        ESP_LOGE(TAG, "创建 HTTP 客户端失败");
        return ESP_FAIL;
    }
    esp_http_client_set_header(client, "Content-Type", content_type);

    int64_t t0 = esp_timer_get_time();

    if (esp_http_client_open(client, head_len + len + tail_len) != ESP_OK) {
        ESP_LOGE(TAG, "连不上 %s（查：服务器地址对不对、服务端是不是在跑、"
                      "设备这个 WiFi 能不能出网）", app_config_url());
        esp_http_client_cleanup(client);
        return ESP_FAIL;
    }

    esp_http_client_write(client, head, head_len);
    esp_http_client_write(client, (const char *)jpeg, len);
    esp_http_client_write(client, tail, tail_len);

    esp_http_client_fetch_headers(client);
    out->http_status = esp_http_client_get_status_code(client);

    char resp[1024] = {0};
    int n = esp_http_client_read_response(client, resp, sizeof(resp) - 1);
    esp_http_client_close(client);
    esp_http_client_cleanup(client);

    out->elapsed_ms = (int)((esp_timer_get_time() - t0) / 1000);

    if (n <= 0) {
        ESP_LOGW(TAG, "没收到响应（HTTP %d，%d ms）", out->http_status, out->elapsed_ms);
        return ESP_FAIL;
    }
    ESP_LOGI(TAG, "回包(%d 字节, %d ms): %s", n, out->elapsed_ms, resp);

    out->code = json_int(resp, "code", -1);
    out->member_id = json_int(resp, "member_id", 0);
    out->similarity = json_float(resp, "similarity", 0.0f);
    json_str(resp, "name", out->name, sizeof(out->name));

    return ESP_OK;
}
