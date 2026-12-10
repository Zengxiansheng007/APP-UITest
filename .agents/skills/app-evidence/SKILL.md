---
name: app-evidence
description: 按 Android 模块任务、用例版本、探索或回放尝试和步骤查找原件。用于清洗候选图、区分重试和补图、核对业务读值及证据缺口。Use for offline task evidence, screenshot selection and independent control readings.
---

从 Android P0 项目根目录执行 `python -m p0.evidence_entry request.json`。使用 UTF-8 JSON 请求，例如：

```json
{"root":"runs/demo","kind":"replay","attempt":"demo-run","review_id":"case-01","version":1,"step":2}
```

1. 选择试点材料目录 `root` 和已有尝试。探索使用 `kind=exploration`，回放使用 `kind=replay`。从相应的 `explorations` 或 `replays` 子目录取尝试名；从该尝试的报告取得用例 ID 与整数版本。两者都与工程师所选范围核对。
2. 传入从 1 开始的步骤序号，省略 `step` 可获取全部步骤。程序在标准输出返回 JSON；调用方可把输出保存为索引。调用不会操作设备或创建业务尝试。
3. 在 `steps` 核对步骤、记录读值 `actual` 和报告位置 `source`。从 `artifacts` 打开已核对归属的操作前控件树、现场树或附带截图。`start_screenshot` 只属于尝试起点。`missing` 列出当前步骤缺项，未执行步骤保留定稿描述。报告中声明的文件名保留原貌，展示和交接原件链接时使用 `artifacts`。
4. 索引只描述已存材料。需要独立重判断言时，交给 `app-verify` 读取现场；用户仅点名取证时直接返回选中步骤及缺项。

## 模块探索任务

收尾或中断后，以 `{"root":"runs/demo","task_id":"site-run"}` 从同一入口重建整个任务的索引。可加 `case_id` 和 `step` 精确到一条用例或探索目标的一步。输入应为本轮根目录下的 `tasks/<task_id>/task.json` 及同目录原件。

沿 `cases[].steps[].attempts[]` 查看每次的读值、实际时点和证据缺项。`images[].original` 对应该次已校验原件，`display_path` 可在内容完全一致时指向共享代表图。每次出现分别保留清洗决定、理由、截图用途和观察时点；待核或无关图可从原件复查。补采按新时点回查 `source_gap`。操作回执、录像和控件树由同次 `artifacts` 查找。

需要调整某张图时，先查询当步索引，在同一入口提交该次出现的位置和原图摘要。例如：

```json
{"action":"classify_image","root":"runs/demo","task_id":"site-run","case_id":"P0-01","step":"1","attempt_id":"a1","image_index":1,"sha256":"<索引中的原图 SHA-256>","role":"context","relevance":"irrelevant","reason":"系统输入法遮挡站点名称"}
```

`image_index` 从 1 开始。`role` 可选 `context` 或 `assertion`，`relevance` 可选 `relevant`、`irrelevant` 或 `uncertain`。分类保存在本任务单独的审核记录中。相同内容在另一步的用途可独立选择。原步的 `supplements` 列出补图尝试、时点、结果与缺项。

录像段展示首末解码帧的 PTS。仅对同设备、同会话的完整短段估算步骤所处的偏移。当前短段上限 30 秒，主机历时与片内首末帧间隔的容差为主机历时的 10%，最小 0.25 秒、最大 2 秒。长片、部分原片及时间不一致的段保留原片并标墙钟覆盖未知。已提取的关键帧使用实际解码 PTS。控件预期如需把自然语言映射为具体值，建任务时登记 `expected_value`，采集时在 `read.expected` 提供同值。

分别报告 `business_status` 和 `evidence_gaps`。独立读值要能从同次操作后控件树唯一定位。转场预期需要覆盖对应时间段的画面；选择“待验证”的步骤时一并说明原因。无业务预期的目标使用“已观察”。向 `app-report` 交接任务编号及原件目录。

## Validation

执行 `python -B -m unittest discover -s tests -p test_evidence_entry.py`。现场复核时打开选中步骤的原件，核对路径包含尝试名，复跑后业务尝试数应相同。

任务清洗、尝试切换、补采引用与缺证判定使用 `python -B -m unittest discover -s tests -p test_task_evidence.py` 验证。

## Safety

用例版本不符时请求工程师核对原始报告。链接越过尝试目录或同一文件归属多个步骤时，保留缺项。取证范围限于用户指定的本地试点材料。
