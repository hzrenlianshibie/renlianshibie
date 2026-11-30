# 接口契约 v3（考勤业务层）

> **v3 变更**：识别不再等于打卡。服务端拿到一张脸之后要判断这条记录算上班还是下班、有没有迟到，
> 所以 `/recognize` 的返回多了 `kind` / `status`，并新增班次、补卡、纠错、汇总四组接口。
> 老字段一个没删，v2 的设备端不改代码也能继续跑。

## 变更记录

| 版本 | 日期 | 改了什么 | 为什么 |
|---|---|---|---|
| v1 | 11/11 上午 | 初版冻结：`/attendance`、`/event`、`/members`、`/heartbeat`、`/records`、`/export.csv` | 设备端识别，设备自己记账 |
| v2 | 11/11 下午 | 新增 `/recognize`；`/attendance` 标记废弃 | 识别搬到云端，改为"设备发图、云端记账" |
| v3 | 11/18 | `/recognize` 与 `/records` 增加 `kind`/`status`/`duplicate`；新增 `/shifts`、`/records/manual`、`/corrections`、`/summary` | 产品重心从"认出是谁"转到"记对考勤"（11/16 会议） |
| v3.1 | 11/25 | **§9 全部实现**：`server/attendance_rules.py` + `/shifts`、`/records/manual`、`/corrections`、`/summary`；查询接口支持文档里写的 `from=` 参数 | 契约测试从 19 条扩到 35 条，全过 |

**改约规则**：字段只加不改；必须改语义时，bump 版本、写进上表、两人同时确认。
每次改完跑 `py -3.13 tools/contract_test.py`，**现有 35 条必须全绿**；新增条款要同步补进测试。

设备端（甲）与服务端（乙）唯一的耦合点。**字段只加不改，语义不改。**

- Base URL：`http://<服务器IP>:8000`
- 编码：`application/json; charset=utf-8`
- 时间：**服务端生成**，设备不传 `ts`（v3 起砍掉了设备端时钟，见 §1）。旧接口 `/attendance` 仍收 `ts`，仅作兼容。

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
                  "record_id":12,"elapsed_ms":35,"backend":"local",
                  "kind":"in","status":"normal","duplicate":false,
                  "work_date":"2026-11-18","late_min":0}}
```

**v3 新增的四个字段**（老设备不认识可以忽略，不影响打卡）：

| 字段 | 类型 | 说明 |
|---|---|---|
| kind | str | `in` 上班 / `out` 下班 / `abnormal` 异常卡（落在两个窗口之外，待人工确认） |
| status | str | `normal` / `late` 迟到 / `early_leave` 早退 / `missing` 缺一端 / `abnormal` |
| duplicate | bool | `true` 表示这次没新建记录，按"上班取最早、下班取最晚"被合并了 |
| work_date | str | 归属日期，服务端按本地时区（Asia/Shanghai）切天，设备不用算 |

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
   "ts":1794460800,"received_at":1794460803,"similarity":0.724,"late_s":3,
   "kind":"in","status":"normal","source":"device",
   "work_date":"2026-11-18","late_min":0,"edited":false}
]}}
```

`late_s = received_at - ts`，就是补传延迟。断网测试时看这个数。

v3 追加的字段：`kind` / `status` / `source`（`device` 设备打的、`manual` 后台补的）/ `work_date` /
`late_min`（迟到分钟数，正常为 0）/ `edited`（是否被人改过，改过就能在 §9.4 查到痕迹）。

---

## 6. GET /api/v1/export.csv

同样的查询参数，直接返回文件：

- `Content-Type: text/csv; charset=utf-8`
- **UTF-8 with BOM**（不加 BOM，Excel 打开是乱码）
- 文件名：`attendance_20261111_20261124.csv`

列：`日期,工号,姓名,打卡时间,类型,状态,相似度,补传延迟(秒)`

`类型` 取 `上班/下班/异常`，`状态` 取 `正常/迟到/早退/漏卡/异常`。补卡记录没有相似度，该列留空。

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

---

## 9. 考勤业务接口（v3 新增）

### 9.0 三个枚举，先定死

| 枚举 | 取值 | 含义 |
|---|---|---|
| `kind` | `in` / `out` / `abnormal` | 上班卡 / 下班卡 / 落在两个窗口之外，待人工确认 |
| `status` | `normal` / `late` / `early_leave` / `missing` / `abnormal` | 正常 / 迟到 / 早退 / 缺一端 / 异常 |
| `source` | `device` / `manual` | 设备打的 / 后台补的。导出时要能区分 |

### 9.1 判定规则（服务端实现，设备不参与）

**窗口**：以班次的 `work_start` / `work_end` 为中心，前后各 `window_min`（默认 120 分钟）为判定窗。

```
打卡时刻落在 [work_start - window, work_start + window]  → kind = "in"
打卡时刻落在 [work_end   - window, work_end   + window]  → kind = "out"
两个都不落                                              → kind = "abnormal"
两窗重叠（班次特别短）时以离得近的一端为准
```

**一天多条**：同一 `work_date` 同一 `kind` 只保留一条——`in` 取最早的（`ts` 最小），`out` 取最晚的。
后来的记录不新建，返回 `duplicate: true`，但**原始记录不删**，保留在审计表里。

**状态**：

| status | 条件 |
|---|---|
| `normal` | `in` 的时间 ≤ `work_start + grace_min`，且 `out` 的时间 ≥ `work_end` |
| `late` | `in` 的时间 > `work_start + grace_min`，`late_min = in - work_start` |
| `early_leave` | 有 `in` 有 `out`，但 `out` < `work_end` |
| `missing` | 当天只有 `in` 或只有 `out`（下班卡在次日凌晨才补的，归前一天的 `out`） |
| `abnormal` | 记为 `abnormal` 的卡，不影响统计，等后台处理 |

**跨天**：`00:00—06:00` 打的卡，如果前一天有 `in` 没 `out`，归前一天的 `out`。
这条是为夜班留的口子，第一版可以先不做，但契约里先写着，免得以后改协议。

### 9.2 班次：`POST /api/v1/shifts`、`GET /api/v1/shifts`

**POST**（单条或批量，批量传 `items` 数组，最多 200 条）：

```json
{"items":[
  {"member_id":3,"work_start":"09:00","work_end":"18:00","grace_min":10,"effective_from":"2026-11-01"}
]}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| member_id | int | ✓ | 谁 |
| work_start | str | ✓ | `HH:MM`，24 小时制 |
| work_end | str | ✓ | `HH:MM` |
| grace_min | int | | 迟到宽限分钟，默认 10 |
| effective_from | str | ✓ | `YYYY-MM-DD`，这天起生效 |

幂等键：`(member_id, effective_from)`，重复导入覆盖同一条，不新增。
没配班次的人用全局默认（`09:00—18:00`、宽限 10 分钟），并在返回里标 `"shift":"default"`。

响应：

```json
{"code":0,"data":{"saved":1,"shift":"default"}}
```

**GET**：`GET /api/v1/shifts?member_id=3`（不带参数返回全部），数组按 `effective_from` 倒序。

### 9.3 补卡：`POST /api/v1/records/manual`

管理员替人补一条。**必须填原因**，导出时带 `manual` 标记。

```json
{"member_id":3,"work_date":"2026-11-18","time":"09:05","kind":"in",
 "reason":"忘带工牌","operator":"admin","event_id":"m-20261118-3-in"}
```

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| member_id | int | ✓ | |
| work_date | str | ✓ | `YYYY-MM-DD` |
| time | str | ✓ | `HH:MM` |
| kind | str | ✓ | `in` / `out` |
| reason | str | ✓ | 空字符串直接 1001 |
| operator | str | ✓ | 谁补的，写进审计 |
| event_id | str | | 幂等键，不传则服务端按 `(member_id, work_date, kind)` 生成 |

响应：`{"code":0,"data":{"record_id":131,"status":"normal","duplicate":false}}`

### 9.4 纠错：用户提交、管理员处理

**用户提交**（谁打的卡谁提）：

```json
{"record_id":128,"claimed_time":"08:58","reason":"打卡机时间快了 10 分钟"}
```

响应 `{"code":0,"data":{"correction_id":7,"state":"pending"}}`

**管理员处理**：`PATCH /api/v1/corrections/7`

```json
{"action":"approve","new_time":"08:58","note":"已核对监控"}
```

`action` 只有 `approve` / `reject`。`approve` 时按 `new_time` 重算该人当天的 `kind` / `status`。

**留痕**：每次修改写一条审计（原值、新值、操作人、时刻），`GET /api/v1/corrections?state=pending`
能看到待处理列表。记录被改过之后，`/records` 里 `edited` 为 `true`。

### 9.5 汇总：`GET /api/v1/summary`

查询参数：`from`、`to`（`YYYY-MM-DD`，必填）、`member_id`（可选）。

```json
{"code":0,"data":{"items":[
  {"member_id":3,"name":"张三","work_date":"2026-11-18",
   "in_time":"09:05","out_time":"18:03","duration_min":538,"status":"normal",
   "late_min":0,"early_min":0,"missing":"none","source":"device"}
]}}
```

`duration_min` 缺任一端时为 `null`，不参与平均。`missing` 取值：`none` / `in` / `out`。

### 9.6 新增契约条款（乙补进 contract_test 时照这个写）

1. `/recognize` 认人成功后返回 `kind`，且取值只能是 `in` / `out` / `abnormal`；
2. 同一人同一天第二次上班卡，返回 `duplicate:true` 且 `record_id` 与第一次相同；
3. 迟到的人 `status=late`，`late_min` 等于超出宽限的分钟数；
4. 只有上班卡没下班卡的，`/summary` 里 `missing="out"`、`duration_min=null`；
5. 班次重复导入不新增记录，`saved` 计入覆盖数；
6. 补卡不填 `reason` 返回 `code:1001`；
7. 纠错 `approve` 后 `/records` 里该条 `edited=true`，且能看到审计记录；
8. 没配班次的人走默认 09:00—18:00，返回 `"shift":"default"`。

### 9.7 能调的参数（服务端）

```
SHIFT_WINDOW_MIN=120     判定窗半径（分钟），班次密集时可调小
SHIFT_DEFAULT_START=09:00
SHIFT_DEFAULT_END=18:00
SHIFT_DEFAULT_GRACE=10
```

这些是行为参数，不是协议的一部分；改了不影响设备端。

### 9.8 距离门限：谁来判"离得够不够近"

设备端只判断"画面有没有动静"，**不判断人脸大小**——板子上不跑模型，这是架构决定的。
所以"凑近才能打卡"这条规则落在服务端：

```
检测到的人脸框宽度 < MIN_FACE_WIDTH（默认 110 px，按上传分辨率算）
    → 返回 {"name":null,"reason":"too_far"}，reason 见 §1
    → 不写记录、不返回 kind/status
```

110 px 这个数来自 PC 端实测：VGA 下人脸框达到 110 px 时，同一个人相似度稳定在
0.70—0.90；更小的框分数会掉到阈值以下，与其让它误判，不如直接拒掉。

这是 v3 新增的行为，老设备不受影响（不认识 `too_far` 就当普通失败处理）。

**已实现（11/25）**：`server/recognizer.py` 里判，返回里多带一个 `face_w`（人脸框宽度，像素），
方便调门限时看实际数值。阈值用环境变量改，不用改代码：

```
MIN_FACE_WIDTH=110        低于这个宽度判 too_far
```

实测（11/25，板子拍的你本人）：脸宽 316 px → 正常认出；把门限临时调到 1000 → 同一张图返回
`{"name":null,"reason":"too_far","face_w":316}`，不记账。事件表里也会记一条 `type=too_far`，
用来回看"有多少人是没走近"。 
