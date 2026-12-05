# 河西社区字幕工作室

录排员登记口述史录音的固定转写，编排员选取原录切段并发行固定稿，值班员按收到的清单装场并逐件领屏，场务核清欠播后封册。档案员用原册号查回当天实际交付的字幕和原录出处。

## 运行

需要 Python 3.11 标准库。在项目根目录启动环回服务。

```sh
python3 -B -m loading.server --db subtitles.sqlite3 --port 8765
```

服务监听 `127.0.0.1`。以同一数据库路径重启可继续办理。启动补建缺表，样例数据由调用方显式提交。完整项目回归入口由运行环境提供。

已备尾卡的换序放映由独立的屏机服务承担，与工作台分库分口、经 HTTP 交接，接入约定见 `TAIL_CARDS.md`。

```sh
python3 -B -m display.screen_server --db screen.sqlite3 --port 8766
```

```sh
python3 -B check_project.py
```

整日样例使用独立的临时数据库和环回端口。命令执行真实 HTTP 请求，断言发行、失答恢复、欠播、补齐和隔日查册，并打印一行 `POINTWISE_SCENARIO` JSON。

```sh
python3 -B -m unittest tests.test_daily_workflow.DayWorkflowTests.test_hexi_screening
```

## 时间、身份与出处

窗口写作 `{"start_ms":200,"end_ms":700}`。端点和录音时长都是整数毫秒，窗口左闭右开，满足 `0 <= start_ms < end_ms <= duration_ms`。录音时长须为正数。转写按时间排序，允许相接及空转写。重叠、空白正文及不合法时间退回。正文保留原样。编排按切段提交顺序处理，每一切段内按原录顺序取正长交集。相接或静音贡献零件。每次出现均有独立字位号，完整发行至少有一件。

`revision_id`、`edition_id`、`load_id` 和 `book_id` 是服务发放的正整数。`recording_id`、场次号、`request_id` 和 `unit_id` 为非空白字符串。URL 路径参数按段编码。字位形如 `{"unit_id":"1:1","text":"欢迎","source":{"recording_id":"hexi-01","revision_id":1,"start_ms":200,"end_ms":500}}`。出处理解为该次字位的原录裁后区间。

## JSON HTTP

POST 使用 `Content-Type: application/json` 和 JSON 对象。错误包含可供程序判断的 `error` 字段，输入错误可附 `message`。不合法 JSON 返回 400，缺失或不合法的基本业务参数返回 422。SQLite 写失败返回 500 `storage_error`，该次未成功提交的写入回滚。

| 入口 | 请求字段 | 成功结果与业务错误 |
| --- | --- | --- |
| `POST /sources` | `recording_id`, `duration_ms`, `segments`，每段为时间窗加 `text` | 201 `revision_id`。非法来源为 422 `invalid_source`。 |
| `POST /editions` | `revision_id`, `cuts` | 201 `edition_id`, `revision_id`, `units`。未知修订为 404 `unknown_revision`，非法切段或空稿为 422 `invalid_edition`。 |
| `POST /sessions/{id}/load` | `edition_id`, `units`，提交现场实收清单 | 200 `session_id`, `edition_id`, `load_id`, `unit_count`。未知发行、清单无法核验或原场次绑定其他发行时为 409。 |
| `POST /sessions/{id}/next` | `request_id`, `load_id` | 200 `session_id`, `request_id`, `load_id`, `edition_id`, `actual_sequence`, `unit`。未装为 `not_loaded`，装载号不匹配为 `load_mismatch`，异参复领为 `request_conflict`，新号领尽为 `exhausted`，这些错误均为 409。 |
| `GET /sessions/{id}/receipts/{request}` | 场次号和领取原号 | 200 原首执。无已提交首执为 404 `unknown_receipt`。 |
| `POST /sessions/{id}/close` | `request_id` | 200 `book_id`。未装为 409 `not_loaded`，欠播为 409 `incomplete_delivery` 并返回 `missing_unit_ids`。 |
| `GET /books/{id}` | 册号 | 200 `book_id`, `session_id`, `edition_id`, `load_id`, `close_request_id`, `entries`。每条明细含原领取号、实际序号、固定发行和字位。未知册号为 404 `unknown_book`。 |

装载比对发行的字位号、正文和出处，播放顺序取自发行。格式错误清单返回 `invalid_manifest`。成员不符返回 `manifest_mismatch`，并列出 `missing_unit_ids`、`unexpected_unit_ids`、`duplicate_unit_ids` 和 `changed_unit_ids`。未知发行返回 `unknown_edition`，场次已绑定其他发行返回 `session_already_loaded`。合格的同版复装保留原装载号及进度。

首次成功领取按实际序号从一开始，原号同参返回同一首执。领尽和封册后的同参复领依然有效。查执不推进。欠播收场不占用收场号，补齐可以用同号重试。封册后重复收场返回原号，原册保留封册时的实际顺序、内容和出处。

## 样例的一天

1. 登记 `samples/hexi.json` 里的 `source`，取得固定来源修订。
2. 把该修订号和样例 `cuts` 交给发行入口。
3. 查发行结果，三个字位依次为「欢迎」「欢迎」「下次见」，裁后出处分别为 `[200,500)`、`[600,700)`、`[1000,1200)`。
4. 把现场收到的字位清单交给装载入口，保存装载号。
5. 领第一件。如回包丢失，重开后可用原请求号查回和复领。
6. 请求收场，核对返回的两个欠播字位号。
7. 用两个新号补领，保留两个同文字位各自的首执。
8. 再次收场取得册号，按号读取实交序列。
9. 从同一来源另发新稿，再重开服务，按原册号查回的实交记录仍与封册时一致。
