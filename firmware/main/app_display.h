#pragma once
/* 屏幕显示抽象层。
 *
 * 板子还没到，不知道它自带什么屏（0.96″ OLED / 2.4″ SPI LCD / 什么都没有），
 * 所以先把"显示什么"定下来，"怎么显示"挂在一个可替换的驱动后面。
 *
 * 现在挂的是日志驱动：所有内容打到串口，肉眼可见、能录屏。
 * 屏确认之后，加一个 driver 文件、在 app_display_init 里换一行即可，
 * 上层（main.c）一行都不用动。
 */

#include <stdbool.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    DISP_BOOT = 0,   /* 开机：正在连接 */
    DISP_WAIT,       /* 检测到人，正在识别 */
    DISP_OK,         /* 认出人了 */
    DISP_UNKNOWN,    /* 检测到人但没认出来 */
    DISP_OFFLINE,    /* 网络断了 */
} disp_state_t;

/* 初始化显示。失败不致命：返回错误也照样能打卡，只是没得看。 */
esp_err_t app_display_init(void);

/* 两行字。line2 可以传 NULL。内容按状态自动配颜色（真屏上才有意义）。 */
void app_display_show(disp_state_t state, const char *line1, const char *line2);

/* 屏幕是否可用；没有屏时上层不用为显示操心。 */
bool app_display_ready(void);

#ifdef __cplusplus
}
#endif
