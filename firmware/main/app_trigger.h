#pragma once
/* 触发源：什么时候该拍这一张。
 *
 * 三档，按会上定的优先级：
 *   1 视觉：低分辨率灰度帧做差分，画面有明显变化就认为有人靠近
 *   2 按键：人来了按一下（板载 BOOT 键，不用加器件）
 *   3 语音：不做，只留文档
 *
 * 注意：这里只判断"有动静"，不判断"是不是人脸"。
 * 人脸框够不够大交给服务端判断（见 docs/api.md），板子上不跑模型。
 */

#include <stdbool.h>
#include <stdint.h>

#include "esp_err.h"

#ifdef __cplusplus
extern "C" {
#endif

typedef enum {
    TRIGGER_NONE = 0,   /* 等到超时也没人 */
    TRIGGER_MOTION,     /* 画面有变化 */
    TRIGGER_BUTTON,     /* 按键按下 */
} trigger_src_t;

/* 初始化按键（摄像头由 app_cam_init 负责）。 */
esp_err_t app_trigger_init(void);

/* 阻塞等一次触发。timeout_ms = 0 表示一直等。
 * 返回 TRIGGER_NONE 表示超时，调用方可以借此做心跳或空转。 */
trigger_src_t app_trigger_wait(uint32_t timeout_ms);

/* 打完一次卡调用：把差分基线重置掉。
 * 不重置的话，人站着不动会被当成"画面没变化"，再来一个人也触发不了。 */
void app_trigger_reset(void);

const char *app_trigger_name(trigger_src_t src);

#ifdef __cplusplus
}
#endif
