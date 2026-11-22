#pragma once
/* 板级引脚表 —— 换板子只改这一个文件。
 *
 * 目标板：ESP32-S3 N16R8 + OV2640（11/17 确认）
 * 旧板：   ESP32-CAM（AI-Thinker），留作对照和兜底
 *
 * ESP32-S3 上这些脚不能碰：
 *   GPIO26—32   Flash（SPI0/1 专用）
 *   GPIO33—37   八线 PSRAM（型号里那个 R8 才占这几根）
 *   GPIO19/20   USB D-/D+
 *   GPIO43/44   UART0 控制台（日志从这里出）
 *   GPIO0/3/45/46  strapping，上电电平决定启动模式
 * 剩下的 1—18、21、38、47、48 才能给摄像头用。
 *
 * 注意：下面 S3 的分配是**占位值**，还没在实物上验证过。
 * 如果你这块板的摄像头是排线插在固定座子上，那引脚是板厂定的，
 * 必须照它的原理图改。改完不用动别的文件。
 */

#include "sdkconfig.h"

/* ---------------- ESP32-S3 N16R8（当前目标板） ---------------- */
#if defined(CONFIG_IDF_TARGET_ESP32S3)

#define BOARD_CAM_PIN_PWDN    (-1)   /* 没有电源控制脚就写 -1 */
#define BOARD_CAM_PIN_RESET   (-1)   /* 同上，复位脚一般也悬空 */
#define BOARD_CAM_PIN_XCLK    15
#define BOARD_CAM_PIN_SIOD     4     /* SCCB = 摄像头的 I2C */
#define BOARD_CAM_PIN_SIOC     5

#define BOARD_CAM_PIN_D0      11
#define BOARD_CAM_PIN_D1       9
#define BOARD_CAM_PIN_D2       8
#define BOARD_CAM_PIN_D3      10
#define BOARD_CAM_PIN_D4      12
#define BOARD_CAM_PIN_D5      18
#define BOARD_CAM_PIN_D6      17
#define BOARD_CAM_PIN_D7      16

#define BOARD_CAM_PIN_VSYNC    6
#define BOARD_CAM_PIN_HREF     7
#define BOARD_CAM_PIN_PCLK    13

/* 触发按键：直接复用板载 BOOT 键，不加器件。
 * GPIO0 是 strapping 脚，只在启动瞬间决定启动模式，起来以后当普通输入用没问题，
 * 但别在这上面接外部上拉/下拉，否则可能进不了下载模式。 */
#define BOARD_BUTTON_GPIO      0

/* ---------------- ESP32-CAM（旧板，仅作对照） ---------------- */
#elif defined(CONFIG_IDF_TARGET_ESP32)

#define BOARD_CAM_PIN_PWDN    32
#define BOARD_CAM_PIN_RESET   (-1)
#define BOARD_CAM_PIN_XCLK     0
#define BOARD_CAM_PIN_SIOD    26
#define BOARD_CAM_PIN_SIOC    27
#define BOARD_CAM_PIN_D0       5
#define BOARD_CAM_PIN_D1      18
#define BOARD_CAM_PIN_D2      19
#define BOARD_CAM_PIN_D3      21
#define BOARD_CAM_PIN_D4      36
#define BOARD_CAM_PIN_D5      39
#define BOARD_CAM_PIN_D6      34
#define BOARD_CAM_PIN_D7      35
#define BOARD_CAM_PIN_VSYNC   25
#define BOARD_CAM_PIN_HREF    23
#define BOARD_CAM_PIN_PCLK    22

/* ESP32-CAM 板载没有用户键，背面那颗是复位键，不能当输入用。
 * 要按键就得自己接一个到空闲脚（GPIO13 之类），接好再改这里。 */
#define BOARD_BUTTON_GPIO     13

#else
#error "这个板子还没配引脚表：在 board_config.h 里加一个分支"
#endif

/* 显示屏接哪几个脚，等确认板子带不带屏再填。
 * 现在固件只打日志，不上屏。 */
