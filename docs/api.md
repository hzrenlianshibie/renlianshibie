# 接口契约 v0（架构 v2）

> **v2 变更**：识别搬到云端。设备不再调 `/attendance` 上报记录，改为调 `/recognize` 发一张图，云端认出人后自己入库。

## 变更记录

| 版本 | 日期 | 改了什么 | 为什么 |
|---|---|---|---|
| v1 | 11/11 上午 | 初版冻结：`/attendance`、`/event`、`/members`、`/heartbeat`、`/records`、`/export.csv` | 设备端识别，设备自己记账 |
| v2 | 11/11 下午 | 新增 `/recognize`；`/attendance` 标记废弃 | 识别搬到云端，改为"设备发图、云端记账" |

**改约规则**：字段只加不改；必须改语义时，bump 版本、写进上表、两人同时确认。
每次改完跑 `py -3.13 tools/contract_test.py`，17 条条款全绿才算数。

设备端（甲）与服务端（乙）唯一的耦合点。**字段只加不改，语义不改。**

- Base URL：`http://<服务器IP>:8000`
- 编码：`application/json; charset=utf-8`
- 时间：`ts` 一律是**设备 DS3231 的 Unix 秒**（int，10 位）。服务端另存 `received_at`，两者都要。

---

## 0. 通用约定

### 响应包

```json
{"code": 0, "data": {...}}
```

| code | 含义 | 设备端动作 |
|---|---|---|
| 0 | 成功 | 从队列删除 |
| 1001 | 参数错误（缺字段、类型不对） | 删队列，记一条错误日志 |
| 1002 | 设备未注册（device_id 不在白名单） | 停止重试，屏上提示"设备未配置" |
| 1003 | 签名错误 | 停止重试，同上 |
| 1004 | 时间戳偏差 > 1 天 | 重试一次，仍失败则按服务器时间校准后重发 |
| 1005 | 服务器内部错误 | 保留队列，退避重试 |

HTTP 状态码统一用 200，业务结果看 `code`（设备端解析简单，避免 4xx 触发库的例外逻辑）。

### 幂等

`POST /attendance`、`POST /event` 以 `event_id` 唯一。重放同一个 `event_id`：

- 不新建记录
- 返回 `code:0, data.duplicate: true`
- HTTP 仍然 200

`event_id` 由设备端生成（uuid4），**重传必须带同一个**，不能重发时重新生成。

---

## 1. POST /api/v1/recognize（v3 起的主接口）

设备只发一张图，服务端负责识别并记账。

`Content-Type: multipart/form-data`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| image | file | ✓ | 一帧 JPEG，VGA/720p 均可，30—80 KB |
| device_id | text | | 设备编号，默认 `cam-01` |

```json
{"code":0,"data":{"name":"张三","member_id":1,"similarity":0.87,
                  "record_id":12,"elapsed_ms":35,"backend":"local"}}
```

认不出时 `name` 为 null，并带 `reason`（`no_face` 没检测到脸 / `no_match` 分数不够）：

```json
{"code":0,"data":{"name":null,"reason":"no_match","similarity":0.31,"elapsed_ms":30}}
```

**时间由服务端生成。** v3 砍掉了设备端时钟，设备不再上报 `ts`，记录的 `ts` 即服务端收图时刻。
这是"取消 DS3231"的直接结果：既然断网就不能打卡，本地时钟没有存在意义。

**识别后端可切换**（不改变上面的协议）：

```
默认                       本地 SFace（models/ 下两个 onnx，离线兜底）
FACE_BACKEND=cloud         走云端商用 API，需再配 CLOUD_API_URL / CLOUD_API_KEY
RECOG_THRESHOLD=0.55       识别阈值，换摄像头必须重标
```

## 1b. POST /api/v1/attendance（旧接口，设备端识别时代）

> 识别搬到云端后，设备不再调这个接口。保留文档供参考。

## 1. POST /api/v1/attendance

打卡成功上报。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| device_id | str | ✓ | 如 `cam-01`，出厂写死 |
| event_id | str | ✓ | uuid4，幂等键 |
| member_id | int | ✓ | 1—30 |
| name | str | ✓ | 冗余存一份，便于换服务端时对比 |
| ts | int | ✓ | 设备 RTC 的 Unix 秒 |
| similarity | float | ✓ | 余弦相似度，保留 3 位 |
| mode | str | | `checkin` / `checkout`，v0 只发 `checkin` |
| quality | float | | 可选：脸框宽 / 模糊度，用于事后分析 |

```json
{
  "device_id": "cam-01",
  "event_id": "b7f3c2e1-5d0a-4c33-9c1e-0f7a2b9d4e11",
  "member_id": 3,
  "name": "张三",
  "ts": 1794460800,
  "similarity": 0.724,
  "mode": "checkin"
}
```

响应：

```json
{"code": 0, "data": {"record_id": 128, "duplicate": false}}
```

服务端落库时 `record_id` 自增，`duplicate:true` 表示这次是重放。

---

## 2. POST /api/v1/event

识别失败/异常事件。**每一次失败都上报**，阈值靠这些数据回来标定，不是靠猜。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| device_id | str | ✓ | |
| event_id | str | ✓ | 幂等键 |
| ts | int | ✓ | |
| type | str | ✓ | `no_face` / `low_similarity` / `bad_quality` / `error` |
| similarity | float | | 最高候选分，`low_similarity` 时必填 |
| reason | str | | 如 `too_far`、`blur`、`dark`、`camera_timeout` |

```json
{"device_id":"cam-01","event_id":"c1...","ts":1794460900,
 "type":"low_similarity","similarity":0.41,"reason":"too_far"}
```

---

## 3. POST /api/v1/members

设备端本地注册完成后，把工号与姓名同步过来（v0 不在网页上传照片）。

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| member_id | int | ✓ | 幂等键，覆盖写 |
| name | str | ✓ | |
| enrolled_at | int | ✓ | 注册时刻（设备时间） |
| feature_version | str | ✓ | 如 `sface-int8-v1`，换模型时能识别出旧数据 |

```json
{"member_id":3,"name":"张三","enrolled_at":1794460000,"feature_version":"sface-int8-v1"}
```

---

## 4. POST /api/v1/heartbeat

每 10 分钟一次。用来做在线状态和 24 小时稳定性核对。

| 字段 | 类型 | 说明 |
|---|---|---|
| device_id | str | |
| ts | int | 设备时间 |
| uptime_s | int | 上电时长，**判断是不是偷偷重启过** |
| free_heap | int | 剩余内存字节 |
| rssi | int | WiFi 信号，负数 |
| queue_depth | int | 离线队列积压条数 |
| success_rate_1h | float | 近 1 小时识别成功率 |

---

## 5. GET /api/v1/records

查询参数：`from`、`to`（`YYYY-MM-DD`）、`member_id`（可选）、`limit`（默认 200）。

```json
{"code":0,"data":{"total":37,"items":[
  {"record_id":128,"member_id":3,"name":"张三",
   "ts":1794460800,"received_at":1794460803,"similarity":0.724,"late_s":3}
]}}
```

`late_s = received_at - ts`，就是补传延迟。断网测试时看这个数。

---

## 6. GET /api/v1/export.csv

同样的查询参数，直接返回文件：

- `Content-Type: text/csv; charset=utf-8`
- **UTF-8 with BOM**（不加 BOM，Excel 打开是乱码）
- 文件名：`attendance_20261111_20261124.csv`

列：`日期,工号,姓名,打卡时间,相似度,补传延迟(秒)`

---

## 7. 离线队列（设备端）

- 位置：LittleFS `/queue.jsonl`，一行一条 JSON
- 上限：2000 条，超了**丢最旧**
- 顺序：补传按 `ts` 正序，每条间隔 200 ms，别一口气打满
- 重试：1s → 2s → 4s → 8s，封顶 60s；`code:1001/1002/1003` 不重试
- 掉电语义：先写队列再发，掉电最多丢当次一条

---

## 8. 设备鉴权（v0 最简）

请求头 `X-Device-Id` + `X-Sign`：

```
sign = md5(device_id + secret + str(ts))
```

`secret` 预置在设备 NVS 里。v0 局域网内够用，上公网前换 HMAC-SHA256 + 时间窗。
