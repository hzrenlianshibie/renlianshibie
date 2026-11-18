# 人脸考勤机 v0

ESP32-CAM 本地识别人脸 → 上报打卡 → 网页出表。v0 只做一条链路：

> 站到 0.5 米内 → 检测 → 对齐 → 512 维特征 → 1:N 比对 → 屏幕显示 → 上报 → 网页可查可导

> **架构已变更（11/11）**：人脸识别从板端搬到云端商用 API，ESP32 只负责拍照、上传、显示。
> 断网不可打卡、人脸出设备这两条取舍，见《人脸考勤机-v0实施计划.docx》第一节。

**边界（写死，别扩）**：单人正脸、10 人库容、局域网内上报、不插 TF 卡、不传原图、不做活体、不做小程序。

---

## 目录

| 目录 | 归谁 | 放什么 |
|---|---|---|
| `firmware/` | 甲 | ESP-IDF 工程：相机、检测、特征、屏、声光、离线队列、上报 |
| `server/` | 乙 | FastAPI + SQLite + 查询页 + CSV 导出 |
| `tools/` | 公共 | `check_env.py` 环境自检、`download_models.py` 拉模型、`pc_pipeline.py` PC 参考链路、`mock_device.py` 造数据、`eval_threshold.py` 阈值标定 |
| `data/test/` | 公共 | 测试集，3 人 × 5 张 × 3 种光（**不进 git**） |
| `models/` | 公共 | YuNet / SFace 的 onnx（**不进 git**） |
| `docs/` | 公共 | `api.md` 接口契约、`test-log.md` 测试记录 |

---

## 接口契约（第一天冻结，之后只加字段不改语义）

| 方法 | 路径 | 用途 | 幂等键 |
|---|---|---|---|
| POST | `/api/v1/recognize` | **设备发一张图，服务端识别并记账（v3 主接口）** | 每次一张图 |
| POST | `/api/v1/attendance` | 打卡上报（旧接口，设备端识别时代） | `event_id` |
| POST | `/api/v1/event` | 失败事件（未检出 / 相似度不足 / 质量不合格） | `event_id` |
| POST | `/api/v1/members` | 注册后同步工号与姓名 | `member_id`（覆盖写） |
| POST | `/api/v1/heartbeat` | 每 10 分钟心跳 | 无 |
| GET | `/api/v1/records` | 按人按天查询 | 只读 |
| GET | `/api/v1/export.csv` | 导出 CSV（Excel 直接打开） | 只读 |
| POST/GET | `/api/v1/shifts` | 班次维护（每人上下班时间、宽限） | `(member_id, effective_from)` |
| POST | `/api/v1/records/manual` | 后台补卡，必须填原因 | `event_id` |
| POST/PATCH | `/api/v1/corrections` | 用户提纠错、管理员处理 | `correction_id` |
| GET | `/api/v1/summary` | 按天汇总：上下班、在岗时长、迟到 | 只读 |

> v3 起，`/recognize` 不只回答"是谁"，还回答"这条算上班还是下班、有没有迟到"——多返回 `kind`、`status`、
> `duplicate`、`work_date` 四个字段。老字段一个没删。

字段级定义、错误码、离线队列格式见 **[docs/api.md](docs/api.md)**，README 不重复。

最小报文：

```json
POST /api/v1/attendance
{
  "device_id": "cam-01",
  "event_id": "b7f3c2e1-...",
  "member_id": 3,
  "name": "张三",
  "ts": 1794460800,
  "similarity": 0.72,
  "mode": "checkin"
}
→ {"code": 0, "data": {"duplicate": false}}
```

---

## 本地起步

```bash
# 1. 环境自检（会告诉你缺什么）
py -3.13 tools/check_env.py

# 2. 补依赖（cv2 / numpy / pillow 已具备，只差服务端那两件）
py -3.13 -m pip install -r requirements.txt

# 3. 拉模型（会自动试多个镜像，约 38 MB）
py -3.13 tools/download_models.py
```

`tools/check_env.py` 全绿即可进入下一步。

## 跑服务端

```bash
# 1. 起服务（前台，Ctrl+C 停）
py -3.13 server\app.py

# 2. 另开一个窗口，灌 200 条假数据
py -3.13 tools\mock_device.py

# 3. 浏览器打开
#    http://127.0.0.1:8000
```

页面上能看：记录表、四个统计卡、失败事件（调阈值用）、设备心跳。右上「导出 CSV」直接下 Excel 能打开的文件（UTF-8 带 BOM）。

**鉴权**：`server/devices.json` 不存在时是开发模式（不校验签名）；把它按
[server/devices.example.json](server/devices.example.json) 建出来，就会校验
`X-Sign = md5(device_id + secret + ts)`，签错返回 `code:1003`。


**识别后端可切换**：`server/recognizer.py` 默认用本地 SFace（`models/` 下两个 onnx，离线兜底）；
设置环境变量 `FACE_BACKEND=cloud` 后走云端商用 API（需再配 `CLOUD_API_URL` / `CLOUD_API_KEY`）。
阈值 `RECOG_THRESHOLD` 默认 0.55，**换摄像头必须重标**。

数据库是 `server/attendance.db`，想重来直接删掉它——下次启动自动建表。

---

## 环境

| 项 | 版本 | 说明 |
|---|---|---|
| Python | 3.13.5 | `py -3.13` 启动器；系统 PATH 里的 `python` 是 msys2 的 3.14，**没有 pip，别用** |
| opencv | 4.13.0 | `opencv-python` 即可，`FaceDetectorYN` / `FaceRecognizerSF` 已在主包 objdetect 里，**不需要 contrib** |
| numpy | 2.4.3 | |
| 模型 | YuNet 2023mar（232,589 B）+ SFace 2021dec（38,696,353 B） | 放 `models/`，`download_models.py` 会校验 sha256 |

---

## 已知坑（踩过的，别再踩）

**1. 中文路径会让 OpenCV 的 ONNX 读取器报 `Can't read ONNX file`。**
本项目目录叫「人脸考勤机」，直接 `cv2.FaceDetectorYN.create("models/xxx.onnx", ...)` 必挂。
`pc_pipeline.py` 里的 `ascii_path()` 会自动把模型拷到 `%TEMP%\dsh_face_models\` 再加载；
你自己写脚本时要照做。

**2. `cv2.imwrite` 在中文路径上静默失败**——返回 `False`，不抛异常，图就是没写出来。
要先 `cv2.imencode` 再 `Path.write_bytes`。

**3. GitHub 直连不通**（`raw.githubusercontent.com` 连接被重置）。
模型走 HuggingFace 镜像 `hf-mirror.com`，OpenCV 官方在那儿有 `opencv/face_detection_yunet`
和 `opencv/face_recognition_sface`。

**4. 维度别混。** 板子上的 ESP-DL FaceNet 是 **512 维**；PC 参考实现的 SFace 是 **128 维**。
两者特征空间无关，特征向量绝不能互相喂。

**5. 别用 PATH 里的 `python`。** 那是 msys2 的 3.14，没有 pip。一律 `py -3.13`。

---

## 协作约定

- **接口第一天冻结**：字段只加不改、语义不改；要改两人同时在场，改完当天更新 `docs/api.md`。
- **主干永远能跑**：半成品不进 `main`，每天睡前合并一次，合不上当天解决。
- **站会只说三句**：昨天做了什么、今天做什么、卡在哪。十五分钟，超时散会。
- **测试要留痕**：每次验证在 `docs/test-log.md` 记一行，没有记录不算完成。

---

## 参数（开工前定死，只允许因为数据改）

| 参数 | 初值 |
|---|---|
| 拍照分辨率 | 800 × 600（VGA） |
| 上传格式 | JPEG 质量 80，30—60 KB |
| 识别位置 | 云端商用 API（腾讯 / 百度 / 阿里） |
| 业务阈值 | 厂商相似度 ≥ 80（0—100 分制） |
| 端侧质量门限 | 脸宽 ≥ 100 px、亮度 40—220、拉普拉斯方差 ≥ 100 |
| 超时重试 | 3 秒超时，重试 1 次 |
| 单次预算 | 2 秒（含网络往返） |

> PC 端的 YuNet + SFace 只是**流程参考**，和板子上的 MTMN + FaceNet 不是同一个模型，特征向量绝不能混用；
> 能搬的是流程、参数形状、质量门限和评测方法。
