/* 屏幕显示：现在只有一个"日志驱动"，将来换真屏只加一个 driver。
 *
 * 为什么先做抽象：板子没到，屏是 0.96″ OLED（I²C)、2.4″ SPI LCD，还是根本没有，
 * 现在都不知道。把"显示什么"和"怎么显示"分开，等到货那天只补一个文件。
 *
 * 状态 → 内容对照（真屏接上以后照这张表排版）：
 *   DISP_BOOT     正在连接…        / 设备编号
 *   DISP_WAIT     识别中…          / 请稍候
 *   DISP_OK       张三 已打卡      / 09:05（或"迟到 5 分"）
 *   DISP_UNKNOWN  没认出来         / 请靠近一点
 *   DISP_OFFLINE  网络断开         / 正在重连
 */
#include "app_display.h"

#include <stdio.h>

#include "esp_log.h"
#include "sdkconfig.h"

static const char *TAG = "disp";
static bool s_ready = false;

/* ---------------- 驱动接口（将来 SPI/I²C 屏实现这几个） ---------------- */
typedef struct {
    const char *name;
    esp_err_t (*init)(void);
    void (*show)(disp_state_t state, const char *line1, const char *line2);
} disp_driver_t;

static esp_err_t log_init(void)
{
    /* 日志驱动不需要初始化。真屏在这里做 I²C/SPI 初始化、清屏、点亮背光。 */
    return ESP_OK;
}

static void log_show(disp_state_t state, const char *line1, const char *line2)
{
    const char *mark;
    switch (state) {
    case DISP_OK:      mark = "[ OK ]"; break;
    case DISP_UNKNOWN: mark = "[ ?? ]"; break;
    case DISP_OFFLINE: mark = "[ !!!]"; break;
    case DISP_WAIT:    mark = "[ .. ]"; break;
    default:           mark = "[ .. ]"; break;
    }
    if (line2 && line2[0]) {
        ESP_LOGI(TAG, "%s %s | %s", mark, line1 ? line1 : "", line2);
    } else {
        ESP_LOGI(TAG, "%s %s", mark, line1 ? line1 : "");
    }
}

static const disp_driver_t log_driver = {
    .name = "log",
    .init = log_init,
    .show = log_show,
};

/* 现在只有日志驱动。屏确认后改成 &ssd1306_driver 或 &st7789_driver。 */
static const disp_driver_t *s_drv = &log_driver;

esp_err_t app_display_init(void)
{
    esp_err_t err = s_drv->init();
    if (err != ESP_OK) {
        ESP_LOGW(TAG, "显示初始化失败（%s），继续跑，只是没得看", esp_err_to_name(err));
        s_ready = false;
        return err;
    }
    s_ready = true;
    ESP_LOGI(TAG, "显示就绪（驱动：%s）。屏没接也照样能打卡，结果看串口。", s_drv->name);
    return ESP_OK;
}

void app_display_show(disp_state_t state, const char *line1, const char *line2)
{
    s_drv->show(state, line1, line2);
}

bool app_display_ready(void)
{
    return s_ready;
}
