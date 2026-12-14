/* 运行时配置存 NVS。
 *
 * NVS 里的键：url / ssid / pass，命名空间 cfg。
 * 读不到就用 Kconfig 默认值，并立刻写回——这样"第一次烧录"和"后来改过"是同一套代码路径。
 */
#include "app_config.h"

#include <string.h>

#include "esp_log.h"
#include "nvs.h"
#include "nvs_flash.h"
#include "sdkconfig.h"

static const char *TAG = "cfg";
static const char *NS = "cfg";

static char s_url[APP_CFG_URL_MAX];
static char s_ssid[APP_CFG_SSID_MAX];
static char s_pass[APP_CFG_PASS_MAX];
static bool s_is_default = true;

static bool valid_url(const char *u)
{
    return u && (strncmp(u, "http://", 7) == 0 || strncmp(u, "https://", 8) == 0);
}

static esp_err_t read_str(nvs_handle_t h, const char *key, char *out, size_t n)
{
    size_t len = n;
    esp_err_t err = nvs_get_str(h, key, out, &len);
    if (err != ESP_OK) {
        out[0] = '\0';
    }
    return err;
}

esp_err_t app_config_set_url(const char *url)
{
    if (!valid_url(url)) {
        ESP_LOGE(TAG, "地址不合法（要以 http:// 或 https:// 开头）：%s", url ? url : "(空)");
        return ESP_ERR_INVALID_ARG;
    }
    if (strlen(url) >= APP_CFG_URL_MAX) {
        ESP_LOGE(TAG, "地址太长（上限 %d 字节）", APP_CFG_URL_MAX - 1);
        return ESP_ERR_INVALID_SIZE;
    }

    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_set_str(h, "url", url);
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    if (err == ESP_OK) {
        snprintf(s_url, sizeof(s_url), "%s", url);
        s_is_default = false;
        ESP_LOGI(TAG, "地址已保存：%s", s_url);
    }
    return err;
}

esp_err_t app_config_set_wifi(const char *ssid, const char *pass)
{
    if (!ssid || strlen(ssid) == 0 || strlen(ssid) >= APP_CFG_SSID_MAX) {
        return ESP_ERR_INVALID_ARG;
    }
    if (pass && strlen(pass) >= APP_CFG_PASS_MAX) {
        return ESP_ERR_INVALID_SIZE;
    }

    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    err = nvs_set_str(h, "ssid", ssid);
    if (err == ESP_OK && pass) {
        err = nvs_set_str(h, "pass", pass);
    }
    if (err == ESP_OK) {
        err = nvs_commit(h);
    }
    nvs_close(h);
    if (err == ESP_OK) {
        snprintf(s_ssid, sizeof(s_ssid), "%s", ssid);
        if (pass) {
            snprintf(s_pass, sizeof(s_pass), "%s", pass);
        }
        s_is_default = false;
        ESP_LOGI(TAG, "WiFi 已保存：%s（重启后生效）", s_ssid);
    }
    return err;
}

esp_err_t app_config_init(void)
{
    /* 确保 NVS 已初始化（main 里已经 init 过，这里再保险一次） */
    esp_err_t err = nvs_flash_init();
    if (err == ESP_ERR_NVS_NO_FREE_PAGES || err == ESP_ERR_NVS_NEW_VERSION_FOUND) {
        nvs_flash_erase();
        err = nvs_flash_init();
    }

    nvs_handle_t h;
    if (nvs_open(NS, NVS_READWRITE, &h) != ESP_OK) {
        ESP_LOGW(TAG, "NVS 打不开，只能用编译期默认值");
        snprintf(s_url, sizeof(s_url), "%s", CONFIG_CAM_SERVER_URL);
        snprintf(s_ssid, sizeof(s_ssid), "%s", CONFIG_CAM_WIFI_SSID);
        snprintf(s_pass, sizeof(s_pass), "%s", CONFIG_CAM_WIFI_PASSWORD);
        return ESP_OK;
    }

    bool seeded = false;

    if (read_str(h, "url", s_url, sizeof(s_url)) != ESP_OK || !valid_url(s_url)) {
        snprintf(s_url, sizeof(s_url), "%s", CONFIG_CAM_SERVER_URL);
        nvs_set_str(h, "url", s_url);
        seeded = true;
    }
    if (read_str(h, "ssid", s_ssid, sizeof(s_ssid)) != ESP_OK || s_ssid[0] == '\0') {
        snprintf(s_ssid, sizeof(s_ssid), "%s", CONFIG_CAM_WIFI_SSID);
        nvs_set_str(h, "ssid", s_ssid);
        seeded = true;
    }
    if (read_str(h, "pass", s_pass, sizeof(s_pass)) != ESP_OK) {
        snprintf(s_pass, sizeof(s_pass), "%s", CONFIG_CAM_WIFI_PASSWORD);
        nvs_set_str(h, "pass", s_pass);
        seeded = true;
    }
    if (seeded) {
        nvs_commit(h);
    }
    nvs_close(h);

    s_is_default = (strcmp(s_url, CONFIG_CAM_SERVER_URL) == 0 &&
                    strcmp(s_ssid, CONFIG_CAM_WIFI_SSID) == 0);

    ESP_LOGI(TAG, "配置就绪：WiFi=%s  地址=%s%s", s_ssid, s_url,
             s_is_default ? "（仍是编译期默认值）" : "");
    return ESP_OK;
}

const char *app_config_url(void)
{
    return s_url[0] ? s_url : CONFIG_CAM_SERVER_URL;
}

const char *app_config_ssid(void)
{
    return s_ssid[0] ? s_ssid : CONFIG_CAM_WIFI_SSID;
}

const char *app_config_pass(void)
{
    return s_pass[0] ? s_pass : CONFIG_CAM_WIFI_PASSWORD;
}

bool app_config_is_default(void)
{
    return s_is_default;
}

esp_err_t app_config_reset(void)
{
    nvs_handle_t h;
    esp_err_t err = nvs_open(NS, NVS_READWRITE, &h);
    if (err != ESP_OK) {
        return err;
    }
    nvs_erase_all(h);
    nvs_commit(h);
    nvs_close(h);
    ESP_LOGW(TAG, "配置已清空，重启后回到编译期默认值");
    return ESP_OK;
}
