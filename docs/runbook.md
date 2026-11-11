# 运行手册

照这个跑一遍，十分钟内能把今天做的所有东西都验一遍。

---

## 第 0 步：进对目录（最容易错的一步）

```powershell
cd "C:\Users\TonyWang\Desktop\人脸考勤机"
```

**判断标准**：提示符里出现 `人脸考勤机` 才算进去。看到 `PS C:\Users\TonyWang>` 就是没进，
后面所有命令都会报 `can't open file`。

> 不想每次 cd：双击项目根目录的 `run.cmd`，它会自动切目录跑自检。

---

## 第 1 步：环境体检（10 秒）

```powershell
py -3.13 tools\check_env.py
```

期望最后一行：`环境就绪。 模型齐了，可以跑 tools/pc_pipeline.py。`

这一条只看“东西齐不齐”：Python、opencv、fastapi、两个模型文件、六个目录。

---

## 第 2 步：识别链路（30 秒，看数字）

```powershell
py -3.13 tools\pc_pipeline.py
```

期望看到：

```
样本 58，其中跳过 0
同人 113 对：min 0.429  mean 0.686  max 0.916
异人 1540 对：min -0.195 mean 0.085  max 0.352

安全区间：0.352 < 阈值 < 0.429
建议阈值 0.39（取中点；FAR 优先就往上挪）
该阈值下：误认率 0.0%，重试率 0.0%
```

**只看一件事**：`同人最低分 > 异人最高分`。现在是 0.429 > 0.352，间隙 0.077，
说明这 12 个人能被干净地分开。如果哪天变成“重叠了”，就是改坏了。

还会输出一张 `outputs/similarity.csv`（58×58 相似度矩阵）和 `outputs/embeddings.npz`。

---

## 第 3 步：脸谱图（看数据有没有串人）

```powershell
py -3.13 tools\contact_sheet.py
```

生成 `outputs/contact_sheet.jpg`：每行一个人，五张对齐后的 112×112 脸。
肉眼确认同一行是不是同一个人——这比看分数直观。

---

## 第 4 步：起服务端

**开一个新窗口**（第一个窗口别关，后面还要用）：

```powershell
cd "C:\Users\TonyWang\Desktop\人脸考勤机"
py -3.13 server\app.py
```

期望输出：

```
INFO:     Uvicorn running on http://0.0.0.0:8000
```

**这个窗口要一直开着**，关了服务就停。停服务按 `Ctrl+C`。

---

## 第 5 步：灌假数据（再开一个窗口）

```powershell
cd "C:\Users\TonyWang\Desktop\人脸考勤机"
py -3.13 tools\mock_device.py
```

期望：

```
成员 12 人已同步
打卡 200 条（含重复重发 8 条）　失败事件 8 条
```

> 重复跑会累加记录（`event_id` 不同）。想从零开始：停掉服务、删 `server\attendance.db`、重起。

---

## 第 6 步：看网页

浏览器打开：

```
http://127.0.0.1:8000
```

应该看到四个数字卡（记录条数 200、涉及人数 12、延迟中位数、补传条数）、
一张打卡记录表、失败事件表、设备心跳表。

右上「导出 CSV」下一个文件，用 Excel 打开，中文不该乱码。

---

## 第 7 步：全量自检（服务在跑的时候跑，才能全绿）

```powershell
py -3.13 tools\verify_all.py
```

期望最后两行：

```
通过 41　失败 0　跳过 0
全部通过。
```

它做六件事：查文件、查依赖、比模型 sha256、**重跑一遍识别链路比对基线数字**、
实地请求服务端接口、解析计划书 docx。

> 服务没起时，第 5 部分会跳过，显示「通过 34 跳过 7」，这是正常的。

---

## 命令速查

| 想干什么 | 命令 |
|---|---|
| 环境体检 | `py -3.13 tools\check_env.py` |
| 全量自检 | `py -3.13 tools\verify_all.py` |
| 接口契约测试 | `py -3.13 tools\contract_test.py` |
| 识别 + 阈值 | `py -3.13 tools\pc_pipeline.py` |
| 单张图冒烟 | `py -3.13 tools\pc_pipeline.py --smoke data\test\_smoke\largest_selfie.jpg` |
| 脸谱图 | `py -3.13 tools\contact_sheet.py` |
| 起服务 | `py -3.13 server\app.py` |
| 灌数据 | `py -3.13 tools\mock_device.py` |
| 重新拉模型 | `py -3.13 tools\download_models.py` |

---

## 三个常见错

**1. `can't open file ...\tools\xxx.py`**
没进项目目录。`cd` 进去，看提示符。

**2. `No module named cv2` / `No module named pip`**
用了 PATH 上的 `python`（msys2 3.14，没装这些）。一律用 `py -3.13`。

**3. `[Errno 10048] address already in use`**
8000 端口被占，多半是上一个服务窗口没关。找到那个窗口 `Ctrl+C`，或者换个端口：
`py -3.13 -m uvicorn server.app:app --port 8001`
