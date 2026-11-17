# firmware（甲 · 设备端）

ESP32-S3 N16R8 拍照 → 上传云端 → 屏上显示结果。**板子上不跑模型**，算力不在这一端。

## 板型：ESP32-S3 N16R8（11/17 确认）

| 项 | 值 | 影响 |
|---|---|---|
| 主控 | ESP32-S3（双核 Xtensa LX7，带向量指令，能跑 esp-dl） | 旧板 ESP32-CAM 跑不了新版 esp-dl，这是换板的直接原因 |
| Flash | 16 MB | 型号里的 **N16** |
| PSRAM | 8 MB **Octal** SPI，1.8 V | 型号里的 **R8**；必须 `CONFIG_SPIRAM_MODE_OCT=y`，写成 QIO 会认不到或只认到 2 MB |
| 摄像头 | ESP32-S3 自带摄像头外设，配 OV2640/GC2145 都行 | **要看这块板有没有排座**，没有的话得自己接线 |
| 屏幕 | 未知 | 板子自带 SPI LCD 的话，显示驱动要重写 |

配置已经写好：`sdkconfig.defaults.esp32s3`（只在 target=esp32s3 时生效，会覆盖 `sdkconfig.defaults` 里的 ESP32-CAM 4 MB 设置）。切目标：

```cmd
firmware\build.cmd set-target esp32s3
```

**还没做的**：真正的引脚分配。S3 的引脚和 ESP32 完全不同（八线 PSRAM 占 33—37，Flash 占 26—32），下面是 ESP32-CAM 的旧分配，**不能照抄**。


## 状态：编译通过

```
Project build complete.
BUILD OK -> C:\esp\attendance-fw\build\attendance_cam.bin   （1004 KB，分区 1.5 MB，剩 33%）
```

目标已经切到 **esp32s3**，`sdkconfig` 里确认过：16 MB Flash、八线 PSRAM、80 MHz。

没接板子，纯编译验证。板子到了还要做三件事：填 WiFi、**重排摄像头引脚**、试屏。


## 怎么编

**双击 `build.cmd`**，或者在终端里：

```cmd
firmware\build.cmd                 :: 编译
firmware\build.cmd menuconfig      :: 填 WiFi 和服务器地址
firmware\build.cmd -p COM3 flash   :: 烧录
firmware\build.cmd -p COM3 monitor :: 看串口
```

## 为什么不在这个目录直接编

项目路径含中文（人脸考勤机），而 **cmake 4.0.3 一读到非 ASCII 路径就崩**（`0xC0000409`，日志里连一行输出都没有）。

这是实测的，不是猜的：我用一个 3 行的最小 C 工程在项目目录下跑 cmake，同样崩。

所以 `build.cmd` 干一件事：把源码镜像到 `C:\esp\attendance-fw`（纯英文），在那儿编。**源码只在项目里维护一份**，别去改 `C:\esp` 那份——下次编译会被覆盖。

> 长期解法：把整个项目挪到纯英文路径（如 `C:\esp\face-attendance`），这个绕行就可以删掉。

## 网络前提（重要）

设备必须能**直接出公网**。学校统一 WiFi 有网页登录，ESP32 过不去（它有 IP，但 HTTP 请求会被劫持到登录页，而它不会点"同意"）。

所以现场用**手机热点**：手机开热点 → 考勤机连热点 → 走运营商网络，不经过校园网认证。

三个注意点：

1. **热点会被自动关闭**。设置里关掉"无设备时自动关闭"，手机插着充电器。
2. **服务端在哪，网络就要对齐**。服务端在云上，设备经热点出公网即可；服务端在笔记本上，**笔记本也要连同一个热点**，否则两边不通。
3. 流量很小：一帧 30—60 KB，一天 60 次约 3 MB。

如果以后要脱离手机（比如真给社团用），配一个 4G 随身 WiFi（80—150 元 + 流量卡），效果一样但不用人管。

## 跑起来该看到什么

```
I (312) main: ===== 人脸考勤机 v0 启动 =====
I (312) main: 设备编号: cam-01
I (322) cam:  摄像头就绪，传感器 PID=0x2145
I (1023) wifi: 拿到 IP: 192.168.1.23
I (1030) main: 准备就绪，开始循环。RSSI = -58 dBm
I (1200) main: 拍到一帧 42113 字节，上传中...
I (1580) upload: 回包(78 字节, 372 ms): {"code":0,"data":{"name":"张三","member_id":3,"similarity":92.4}}
I (1581) main: 认得：张三（工号 3，分数 92.4，372 ms）
```

## 编译期踩过的五个坑（都已在代码里处理）

| # | 坑 | 处理 |
|---|---|---|
| 1 | cmake 4.0.3 遇中文路径崩溃 | 镜像到 `C:\esp\attendance-fw` 再编 |
| 2 | `Kconfig.projbuild` 放工程根目录不生效，`CONFIG_CAM_*` 未定义 | 移到 `main/` 下 |
| 3 | IDF 6.x 已移除 `json`（cJSON）组件 | 手写四个字段的提取，不引外部依赖 |
| 4 | 自定义 `cam_init` 与驱动内部符号重名，链接冲突 | 全部改名 `app_cam_*` |
| 5 | 默认分区只剩 1 MB，链接后 1.04 MB 溢出 | 换 `SINGLE_APP_LARGE`，app 1.5 MB |

第 5 条以后加功能还会再遇到，留意 `check_sizes` 的提示。

## 还没做（按日程往后排）

- PIR 触发（现在是每 5 秒盲拍，浪费流量也浪费电）
- OLED 显示姓名与结果
- 蜂鸣器、补光灯、状态灯
- 失败重试队列、离线缓存
- **HTTPS**（上公网必须换，现在明文 HTTP 只适合局域网）

## 引脚占用（别动）

摄像头占 5/18/19/21/22/23/25/26/27/32/34/35/36/39，PSRAM 占 16/17，Flash 占 6—11。
剩下能用的只有 0/2/4/12/13/14/15/33，`人脸考勤机-硬件连接图.png` 里已经分配好了。
