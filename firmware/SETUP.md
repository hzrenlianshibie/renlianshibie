# 固件环境准备（今天要完成的事）

板子 11/14 到货。目标：**到货当天，插上 USB 就能编译、能烧录**，不在装环境上浪费一天。

完成标准只有一条：`idf.py build` 输出 `Project build complete.`，且不接任何硬件。

---

## 一、装 ESP-IDF

用官方 Windows 在线安装器（自带 Python、工具链、Git，别自己拼）：

1. 打开 <https://dl.espressif.com/dl/esp-idf/>，下 `ESP-IDF Windows Installer`
2. 安装时版本**选 v5.2.x**（不要选最新的 5.3/5.5）
   - 原因：视觉部分要用乐鑫官方的 esp-who / esp-dl 例程，它们对新版 IDF 的兼容性没有保证；5.1/5.2 是验证过的组合
3. 安装过程中会提示“下载源”，**选国内镜像**
4. 安装路径**不要有空格、不要有中文**，用默认的 `C:\Espressif` 就行

装完会多一个开始菜单项 `ESP-IDF 5.2 PowerShell`。**以后编译都从这个快捷方式进**，不要用普通 PowerShell——它要靠这个快捷方式设置环境变量。

---

## 二、验证：编一个空工程

在那个 ESP-IDF PowerShell 窗口里：

```powershell
cd C:\Espressif\frameworks\esp-idf-v5.2.x\examples\get-started\hello_world
idf.py set-target esp32
idf.py build
```

看到这一行就算过：

```
Project build complete. To flash, run:
```

`idf.py set-target esp32` 很重要——ESP32-CAM 是老的 esp32，不是 S3/C3。

---

## 三、再验一步：把 esp-who 拉下来

```powershell
cd C:\Espressif
git clone --recursive https://gitee.com/EspressifSystems/esp-who.git
```

拉完看这个目录在不在：

```
C:\Espressif\esp-who\examples\human_face_detection
```

这个例程就是板子上要跑的人脸检测。**现在能拉下来，到货当天就省半小时。**

如果 gitee 镜像没有，用 GitHub：

```powershell
git clone --recursive https://github.com/espressif/esp-who.git
```

---

## 四、三个已知的坑

**1. 中文路径。**
本项目目录叫「人脸考勤机」。ESP-IDF 的部分工具（esptool、cmake 的部分环节）在中文路径下会报莫名其妙找不到文件的错。
如果 `firmware/` 在项目里编译报路径相关的错，就把它拷到 `C:\esp\attendance-fw` 下编译，编完再同步回来。

**2. Python 冲突。**
安装器自带一个 Python，不要让它和你系统里的 `py -3.13` 混用。编译固件只用 ESP-IDF 快捷方式窗口里的 `python`，跑 PC 端脚本才用 `py -3.13`。两个互不干扰，但**别在同一个窗口里混着用**。

**3. 下载中断。**
工具链加起来 1—2 GB，家庭宽带可能断。断了重跑安装器即可，它会跳过已下载的部分。

---

## 五、装不上怎么办

先别死磕。退路是用 **Arduino IDE**：板子到货后先用 Arduino 的 `CameraWebServer` 例程点亮摄像头，能出图就算硬件没问题；
识别部分再慢慢搞 IDF。这条路少很多环境问题，但 esp-who 的例程用不了。

---

## 完成后回报

把这三条的结果发我：

1. `idf.py build` 是否出现 `Project build complete.`
2. `C:\Espressif\esp-who` 是否拉下来了
3. 装的是哪个版本（5.1 / 5.2 / 别的）

卡在哪一步，把红字原样贴出来。
