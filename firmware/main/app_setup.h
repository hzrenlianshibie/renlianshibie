#pragma once
/* 板子自带的配置页：同一 WiFi 下用手机打开 http://<板子IP>:8080 就能改服务器地址。
 *
 * 为什么不做成配网热点（AP 模式）：那要处理 DNS 劫持、连接时序、页面跳转，
 * 代码量和现场故障点都翻倍。现在改地址不用重烧；改 WiFi 仍然要重烧，
 * 但换场地时重烧一次可以接受。等交付后再补 AP 回落。
 */

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

/* 连上 WiFi 之后调用。起一个 8080 端口的 HTTP 服务。 */
esp_err_t app_setup_start(void);

#ifdef __cplusplus
}
#endif
