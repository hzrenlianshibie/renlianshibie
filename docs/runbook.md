# 运行手册

从零到一个能用的考勤系统。**换一台电脑、换一个人，照这一页能跑起来。**

---

## 第 0 步：进对目录（最容易错的一步）

```powershell
cd "C:\Users\TonyWang\Desktop\人脸考勤机"
```

提示符里出现 `人脸考勤机` 才算进去。看到 `PS C:\Users\TonyWang>` 就是没进，
后面所有命令都会报 `can't open file`。

> 不想每次 cd：双击项目根目录的 `run.cmd`。

---

## 第 1 步：环境体检（10 秒）

```powershell
py -3.13 tools\check_env.py
```

期望最后一行：`环境就绪。 模型齐了，可以跑 tools/pc_pipeline.py。`

只看"东西齐不齐"：Python、opencv、fastapi、两个模型文件、六个目录。

---

## 第 2 步：起服务端（一个窗口，别关）

```powershell
py -3.13 server\app.py
```

期望：`Uvicorn running on http://0.0.0.0:8000`。关掉这个窗口服务就停。

**起服务时会自动补表和补列**，老数据库能直接升上来，不用手动删。

---

## 第 3 步：三个页面

浏览器打开：

| 地址 | 给谁 | 能干什么 |
|---|---|---|
| `http://127.0.0.1:8000/me` | 打卡的人 | 查自己的上下班、录人脸、提纠错 |
| `http://127.0.0.1:8000/admin` | 管理员 | 概览、全员记录、班次、补卡、纠错处理、导出 |
| `http://127.0.0.1:8000/` | 快速看一眼 | 老看板，统计卡 + 记录表 |

三个都是纯前端，一个接口一个请求，不需要装任何东西。

---

## 第 4 步：录一个人，打一次卡

### 有板子

```powershell
firmware\build.cmd menuconfig              # 填 WiFi、服务器地址 http://<本机IP>:8000/api/v1/recognize
firmware\build.cmd -p COM3 flash monitor    # 烧录并看日志
```

人站在镜头前 40 cm，串口应出现：

```
trigger: 画面变化 11%，判为有人
main: 触发源：视觉，上传 34xxx 字节
upload: 回包: {"name":"xxx","kind":"in","status":"normal","similarity":0.7xx}
```

接口地址必须写**局域网 IP**（`192.168.x.x`），不能写 `127.0.0.1`——板子不认识自己的本机地址。
另外 Windows 防火墙要放行 8000：

```powershell
New-NetFirewallRule -DisplayName "attendance-8000" -Direction Inbound -LocalPort 8000 -Protocol TCP -Action Allow
```

### 没板子

```powershell
py -3.13 tools\live_demo.py --enroll 张三     # 用笔记本摄像头录人脸
py -3.13 tools\live_demo.py --api http://127.0.0.1:8000/api/v1/recognize   # 走服务端打卡
```

或者直接在管理台"补卡 / 纠错"里手补一条，验证判定逻辑。

---

## 第 5 步：六条命令，把东西全验一遍

服务开着，依次跑：

| 命令 | 验什么 | 期望 |
|---|---|---|
| `py -3.13 tools\contract_test.py` | 接口契约 | 35 条全过 |
| `py -3.13 tests\test_rules.py` | 考勤规则 | 15 条全过 |
| `py -3.13 tools\e2e_flow.py` | 整条业务链（不依赖板子） | 21 项全过 |
| `py -3.13 tools\verify_all.py` | 全量自检 | 41 项全过 |
| `py -3.13 tools\pc_pipeline.py` | 识别链路与阈值 | 同人最低分 > 异人最高分 |
| `py -3.13 tools\check_env.py` | 环境 | 环境就绪 |

`verify_all.py` 服务没起时会跳过服务相关项，显示"通过 34 跳过 1"，这是正常的。

---

## 第 6 步：识别链路（想标阈值时才跑）

```powershell
py -3.13 tools\pc_pipeline.py
```

```
同人 113 对：min 0.429  mean 0.686  max 0.916
异人 1540 对：min -0.195 mean 0.085  max 0.352
安全区间：0.352 < 阈值 < 0.429
```

**只看一件事**：同人最低分 > 异人最高分，间隙越大越安全。

注意这组数字来自 LFW 数据集（0.39），**实际设备用 0.55**——两套数据不可混用，
换摄像头必须重标，理由见 `docs/test-log.md`。

---

## 数据在哪、怎么清、怎么备份

| 东西 | 位置 | 说明 |
|---|---|---|
| 考勤记录 | `server\attendance.db` | SQLite，所有记录、班次、纠错都在里面 |
| 人脸特征库 | `tools\faces_db.json` | 只存 128 维特征，**不存照片** |
| 演示截图/日志 | `outputs\` | 可删 |

**清空重来**：停服务 → 删 `server\attendance.db` → 重起（表会自动重建）。
**备份**：直接复制这两个文件就是完整备份：

```powershell
Copy-Item server\attendance.db, tools\faces_db.json "备份目录\"
```

---

## 命令速查

| 想干什么 | 命令 |
|---|---|
| 起服务 | `py -3.13 server\app.py` |
| 接口契约 | `py -3.13 tools\contract_test.py` |
| 规则单测 | `py -3.13 tests\test_rules.py` |
| 端到端 | `py -3.13 tools\e2e_flow.py` |
| 全量自检 | `py -3.13 tools\verify_all.py` |
| 环境体检 | `py -3.13 tools\check_env.py` |
| 识别 + 阈值 | `py -3.13 tools\pc_pipeline.py` |
| 看板子画面 | `py -3.13 tools\board_viewer.py --port 8001` |
| PC 演示 | `py -3.13 tools\live_demo.py` |
| 灌假数据 | `py -3.13 tools\mock_device.py` |
| 编译固件 | `firmware\build.cmd` |
| 烧录 | `firmware\build.cmd -p COM3 flash monitor` |

---

## 四个常见错

**1. `can't open file ...\tools\xxx.py`**
没进项目目录。`cd` 进去，看提示符。

**2. `No module named cv2`**
用了 PATH 上的 `python`（可能是 msys2 自带的，没装这些库）。一律用 `py -3.13`。

**3. `[Errno 10048] address already in use`**
8000 端口被占，多半是上一个服务窗口没关。关掉它，或者换端口：
`py -3.13 -m uvicorn server.app:app --port 8001`。

**4. 板子连不上服务**
三件事按顺序查：笔记本和板子是不是同一个热点、地址填的是不是局域网 IP、
防火墙有没有放行 8000。用手机浏览器打开 `http://<本机IP>:8000` 能验证前两条。

---

## 部署上云

看 `deploy/README.md`，里面是从空服务器到跑起来的完整步骤。
