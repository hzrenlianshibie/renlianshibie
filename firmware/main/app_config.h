#pragma once
/* 运行时配置：服务器地址、WiFi 账号密码。
 *
 * 为什么要有这个：这些值原来是编译期常量（Kconfig），换网络或换服务器就得重烧一遍固件。
 * 现在存进 NVS，板子自己起一个配置页，手机上填完保存重启就生效。
 *
 * 优先级：NVS 里有值就用 NVS；没有就用 Kconfig 的默认值，并写回 NVS。
 * 这样第一次烧录仍然能用 menuconfig 那套，之后就不用再烧了。
 */

#include <stdbool.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define APP_CFG_URL_MAX  256
#define APP_CFG_SSID_MAX 33
#define APP_CFG_PASS_MAX 65

esp_err_t app_config_init(void);

const char *app_config_url(void);
const char *app_config_ssid(void);
const char *app_config_pass(void);

/* 保存服务器地址。只接受 http:// 或 https:// 开头，否则返回 ESP_ERR_INVALID_ARG。 */
esp_err_t app_config_set_url(const char *url);

/* 保存 WiFi 账号密码。改完要重启才生效。 */
esp_err_t app_config_set_wifi(const char *ssid, const char *pass);

/* 是否用的还是编译期默认值（配置页上提示用）。 */
bool app_config_is_default(void);

/* 清空配置，下次开机回到 Kconfig 默认值。 */
esp_err_t app_config_reset(void);

#ifdef __cplusplus
}
#endif
