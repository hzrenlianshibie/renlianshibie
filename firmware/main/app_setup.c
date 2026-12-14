/* 配置页：http://<板子IP>:8080
 *
 * 只做一件事——改服务器地址（顺带也能改 WiFi 账号密码，改完重启生效）。
 * 页面是内嵌的一段 HTML，不依赖任何外部资源，断网也能打开。
 */
#include "app_setup.h"

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "app_config.h"
#include "esp_http_server.h"
#include "esp_log.h"
#include "esp_system.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"

static const char *TAG = "setup";

#define BODY_MAX 512
#define PAGE_MAX 3072

static char s_page[PAGE_MAX];

static const char *PAGE_HEAD =
    "<!DOCTYPE html><html lang=zh-CN><head><meta charset=utf-8>"
    "<meta name=viewport content='width=device-width,initial-scale=1'>"
    "<title>考勤机配置</title><style>"
    "body{font:15px/1.7 -apple-system,'Microsoft YaHei',sans-serif;margin:0;background:#f6f8fb;color:#1b2a41}"
    ".c{max-width:520px;margin:0 auto;padding:20px}"
    "h1{font-size:18px;margin:8px 0 4px}"
    ".sub{color:#6b7a90;font-size:13px;margin-bottom:16px}"
    "label{display:block;margin-top:14px;font-size:13px;color:#33465f}"
    "input{width:100%;box-sizing:border-box;padding:9px 11px;margin-top:5px;"
    "border:1px solid #e3e8ef;border-radius:7px;font:inherit;background:#fff}"
    "button{margin-top:20px;width:100%;padding:11px;border:0;border-radius:7px;"
    "background:#1b4d8f;color:#fff;font:inherit;cursor:pointer}"
    ".tip{margin-top:16px;padding:10px 12px;background:#fff8e6;border:1px solid #f0dba8;"
    "border-radius:7px;font-size:13px;color:#7a5c1e}"
    ".done{margin-top:16px;padding:12px;background:#e6f6ec;border:1px solid #b9e3c8;"
    "border-radius:7px;color:#1a7f4b}"
    "</style></head><body><div class=c>";

/* 极简 url-decode：把 %XX 和 + 还原。够用，不引库。 */
static void url_decode(char *s)
{
    char *w = s;
    for (char *r = s; *r; r++) {
        if (*r == '+') {
            *w++ = ' ';
        } else if (*r == '%' && r[1] && r[2]) {
            char hex[3] = {r[1], r[2], 0};
            *w++ = (char)strtol(hex, NULL, 16);
            r += 2;
        } else {
            *w++ = *r;
        }
    }
    *w = '\0';
}

/* 从 a=1&b=2 里取值，写到 out。找不到返回 false。 */
static bool form_get(const char *body, const char *key, char *out, size_t n)
{
    char pat[32];
    snprintf(pat, sizeof(pat), "%s=", key);
    const char *p = strstr(body, pat);
    if (!p) {
        return false;
    }
    p += strlen(pat);
    const char *end = strchr(p, '&');
    size_t len = end ? (size_t)(end - p) : strlen(p);
    if (len >= n) {
        len = n - 1;
    }
    memcpy(out, p, len);
    out[len] = '\0';
    url_decode(out);
    return true;
}

static esp_err_t send_page(httpd_req_t *req, const char *extra)
{
    snprintf(s_page, sizeof(s_page),
             "%s<h1>考勤机配置</h1>"
             "<div class=sub>改完保存，板子会自己重启，不用重新烧录</div>"
             "<form method=post action=/save>"
             "<label>服务器地址</label>"
             "<input name=url value=\"%s\" placeholder=\"https://example.com/api/v1/recognize\">"
             "<label>WiFi 名称</label>"
             "<input name=ssid value=\"%s\">"
             "<label>WiFi 密码</label>"
             "<input name=pass type=password value=\"%s\">"
             "<button type=submit>保存并重启</button></form>"
             "%s"
             "<div class=tip>地址要以 http:// 或 https:// 开头，写到 /api/v1/recognize 为止。"
             "WiFi 改完同样需要重启。</div>"
             "</div></body></html>",
             PAGE_HEAD, app_config_url(), app_config_ssid(), app_config_pass(),
             extra ? extra : "");

    httpd_resp_set_type(req, "text/html; charset=utf-8");
    return httpd_resp_send(req, s_page, HTTPD_RESP_USE_STRLEN);
}

static esp_err_t on_root(httpd_req_t *req)
{
    return send_page(req, NULL);
}

static void restart_task(void *arg)
{
    (void)arg;
    vTaskDelay(pdMS_TO_TICKS(1500));   /* 留时间把响应发出去 */
    ESP_LOGW(TAG, "配置已改，重启生效");
    esp_restart();
}

static esp_err_t on_save(httpd_req_t *req)
{
    char body[BODY_MAX] = {0};
    int total = req->content_len;
    if (total <= 0 || total >= BODY_MAX) {
        return send_page(req, "<div class=done>提交内容为空或过长，没保存</div>");
    }

    int got = httpd_req_recv(req, body, total);
    if (got <= 0) {
        return send_page(req, "<div class=done>读取表单失败，没保存</div>");
    }
    body[got] = '\0';

    char url[APP_CFG_URL_MAX] = {0};
    char ssid[APP_CFG_SSID_MAX] = {0};
    char pass[APP_CFG_PASS_MAX] = {0};

    bool has_url = form_get(body, "url", url, sizeof(url));
    bool has_ssid = form_get(body, "ssid", ssid, sizeof(ssid));
    bool has_pass = form_get(body, "pass", pass, sizeof(pass));

    if (has_url && url[0]) {
        if (app_config_set_url(url) != ESP_OK) {
            return send_page(req,
                             "<div class=done>地址不合法：必须以 http:// 或 https:// 开头</div>");
        }
    }
    if (has_ssid && ssid[0]) {
        app_config_set_wifi(ssid, has_pass ? pass : NULL);
    }

    send_page(req, "<div class=done>已保存，板子将在 2 秒后重启。</div>");
    xTaskCreate(restart_task, "cfg_restart", 2048, NULL, 5, NULL);
    return ESP_OK;
}

static esp_err_t on_status(httpd_req_t *req)
{
    char buf[512];
    snprintf(buf, sizeof(buf),
             "{\"url\":\"%s\",\"ssid\":\"%s\",\"default\":%s}",
             app_config_url(), app_config_ssid(),
             app_config_is_default() ? "true" : "false");
    httpd_resp_set_type(req, "application/json");
    return httpd_resp_send(req, buf, HTTPD_RESP_USE_STRLEN);
}

esp_err_t app_setup_start(void)
{
    httpd_config_t cfg = HTTPD_DEFAULT_CONFIG();
    cfg.server_port = 8080;
    cfg.lru_purge_enable = true;
    cfg.stack_size = 6144;

    httpd_handle_t srv = NULL;
    esp_err_t err = httpd_start(&srv, &cfg);
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "8080 起不来（%s），配置页不可用，但不影响打卡", esp_err_to_name(err));
        return err;
    }

    httpd_uri_t root = {.uri = "/", .method = HTTP_GET, .handler = on_root};
    httpd_uri_t save = {.uri = "/save", .method = HTTP_POST, .handler = on_save};
    httpd_uri_t status = {.uri = "/status", .method = HTTP_GET, .handler = on_status};
    httpd_register_uri_handler(srv, &root);
    httpd_register_uri_handler(srv, &save);
    httpd_register_uri_handler(srv, &status);

    ESP_LOGI(TAG, "配置页已开启：http://<板子IP>:8080  （改地址不用重烧）");
    return ESP_OK;
}
