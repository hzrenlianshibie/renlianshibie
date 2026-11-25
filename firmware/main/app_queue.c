/* 断网缓存：内存里的 FIFO，满了丢最旧。
 *
 * 为什么不立即写 Flash：写 Flash 需要先有一个文件系统分区，而现在的分区表
 * （SINGLE_APP_LARGE）没留位置，要改分区表 + 引入 LittleFS，属于另一件事。
 * 现场最常遇到的是"热点掉了一会儿"，内存队列够用；断电丢卡先接受，
 * 单帧重新登录一次的成本远低于把分区表改坏。
 */
#include "app_queue.h"

#include <stdlib.h>
#include <string.h>

#include "esp_log.h"

static const char *TAG = "queue";

typedef struct {
    uint8_t *buf;
    size_t   len;
} qitem_t;

static qitem_t  s_q[APP_QUEUE_MAX];
static int      s_n = 0;          /* 当前条数，s_q[0] 是最旧的一条 */
static uint32_t s_pushed = 0;
static uint32_t s_dropped = 0;

esp_err_t app_queue_init(void)
{
    for (int i = 0; i < APP_QUEUE_MAX; i++) {
        free(s_q[i].buf);
        s_q[i].buf = NULL;
        s_q[i].len = 0;
    }
    s_n = 0;
    s_pushed = s_dropped = 0;
    ESP_LOGI(TAG, "断网缓存就绪，最多 %d 帧（内存队列，断电会丢）", APP_QUEUE_MAX);
    return ESP_OK;
}

esp_err_t app_queue_push(const uint8_t *jpeg, size_t len)
{
    if (!jpeg || len == 0) {
        return ESP_ERR_INVALID_ARG;
    }

    if (s_n >= APP_QUEUE_MAX) {
        free(s_q[0].buf);
        for (int i = 1; i < s_n; i++) {
            s_q[i - 1] = s_q[i];
        }
        s_n--;
        s_dropped++;
        ESP_LOGW(TAG, "队列满了，丢掉最旧一帧（累计丢 %u）", (unsigned)s_dropped);
    }

    uint8_t *copy = malloc(len);
    if (!copy) {
        ESP_LOGE(TAG, "内存不够，这一帧没法缓存（%u 字节）", (unsigned)len);
        return ESP_ERR_NO_MEM;
    }
    memcpy(copy, jpeg, len);
    s_q[s_n].buf = copy;
    s_q[s_n].len = len;
    s_n++;
    s_pushed++;
    ESP_LOGW(TAG, "已缓存，待补传 %d 帧（累计缓存 %u）", s_n, (unsigned)s_pushed);
    return ESP_OK;
}

const uint8_t *app_queue_head(size_t *len)
{
    if (s_n == 0) {
        if (len) {
            *len = 0;
        }
        return NULL;
    }
    if (len) {
        *len = s_q[0].len;
    }
    return s_q[0].buf;
}

void app_queue_pop(void)
{
    if (s_n == 0) {
        return;
    }
    free(s_q[0].buf);
    for (int i = 1; i < s_n; i++) {
        s_q[i - 1] = s_q[i];
    }
    s_q[s_n - 1].buf = NULL;
    s_q[s_n - 1].len = 0;
    s_n--;
}

int app_queue_len(void)
{
    return s_n;
}

void app_queue_stats(uint32_t *pushed, uint32_t *dropped)
{
    if (pushed) {
        *pushed = s_pushed;
    }
    if (dropped) {
        *dropped = s_dropped;
    }
}
