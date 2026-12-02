---
name: app-evidence
description: 按 Android P0 用例版本、探索或回放尝试和步骤离线找回读值与现场原件。Use when the user requests app-evidence, an offline step evidence index, or missing originals for an attempt.
---

从 Android P0 项目根目录执行 `python -m p0.evidence_entry request.json`。使用 UTF-8 JSON 请求，例如：

```json
{"root":"runs/demo","kind":"replay","attempt":"demo-run","review_id":"case-01","version":1,"step":2}
```

1. 选择试点材料目录 `root` 和已有尝试。探索使用 `kind=exploration`，回放使用 `kind=replay`。从相应的 `explorations` 或 `replays` 子目录取尝试名；从该尝试的报告取得用例 ID 与整数版本。两者都与工程师所选范围核对。
2. 传入从 1 开始的步骤序号，省略 `step` 可获取全部步骤。程序在标准输出返回 JSON；调用方可把输出保存为索引。调用不会操作设备或创建业务尝试。
3. 在 `steps` 核对步骤、记录读值 `actual` 和报告位置 `source`。从 `artifacts` 打开已核对归属的操作前控件树、现场树或附带截图。`start_screenshot` 只属于尝试起点。`missing` 列出当前步骤缺项，未执行步骤保留定稿描述。报告中声明的文件名保留原貌，展示和交接原件链接时使用 `artifacts`。
4. 索引只描述已存材料。需要独立重判断言时，交给 `app-verify` 读取现场；用户仅点名取证时直接返回选中步骤及缺项。

## Validation

执行 `python -B -m unittest discover -s tests -p test_evidence_entry.py`。现场复核时打开选中步骤的原件，核对路径包含尝试名，复跑后业务尝试数应相同。

## Safety

用例版本不符时请求工程师核对原始报告。链接越过尝试目录或同一文件归属多个步骤时，保留缺项。取证范围限于用户指定的本地试点材料。
