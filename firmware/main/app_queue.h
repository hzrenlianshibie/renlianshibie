#pragma once
/* 断网缓存：上传失败的那一帧先存在内存里，等网络好了按顺序补传。
 *
 * 现在的实现是**内存队列**（PSRAM），能扛住网络抖动、热点掉线、服务端重启，
 * 但**扛不住断电**——断电就丢了。断电也要保住的话，得挂一个 Flash 文件系统
 * （要改分区表），那是下一步的事，先把"网断了不丢卡"解决掉。
 *
 * 满了丢最旧的一条：新的人比旧的那张更重要。
 */

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

#define APP_QUEUE_MAX 4

esp_err_t app_queue_init(void);

/* 放一帧进去。满了会丢最旧的一条并计数。 */
esp_err_t app_queue_push(const uint8_t *jpeg, size_t len);

/* 看最旧的那一帧，不取走；返回 NULL 表示队列空。 */
const uint8_t *app_queue_head(size_t *len);

/* 补传成功后调用，删掉最旧那条。 */
void app_queue_pop(void);

int app_queue_len(void);

/* 统计：累计入队、累计因为满而丢掉。 */
void app_queue_stats(uint32_t *pushed, uint32_t *dropped);

#ifdef __cplusplus
}
#endif
