---
name: app-verify
description: 离线复核 Android P0 指定用例版本、尝试和步骤的业务断言。Use for app-verify, an independent XML assertion, or an incorrect-expectation comparison.
---

从项目工作台选择 `app-verify`，也可在 Android P0 项目根目录用 `python -m p0 invoke app-verify --request request.json` 读取 UTF-8 请求。

```json
{"root":"runs/demo","kind":"replay","attempt":"demo-run","review_id":"case-01","version":1,"step":2}
```

1. 从工程师所选用例、原件目录和报告核对版本、尝试及从 1 开始的步骤编号。探索使用 `kind=exploration`，回放使用 `kind=replay`。
2. 默认按该次步骤计划的预期重新比较，可传入字符串 `expected` 进行显式离线对照；结果中的 `expectation_source` 记录来源。原件目录和既有报告保持只读。
3. 返回 `result.status`、预期、实际值、判定依据及 XML 原件位置。相符为 `passed`，不符为 `failed`。没有唯一可见控件、原件缺失、敏感属性或取值不独立时，展示 `pending` 和原因。入口返回 `invalid` 时，请重新核对请求范围。

## Validation

执行 `python -B -m unittest discover -s tests -p test_verify_entry.py`。对照输出中的用例版本、尝试、步骤、读值属性及原件路径，确认缺信号时实际值为空。

## Safety

仅从所选尝试的本地 XML 取值。历史复核无需启动设备或模型。模拟尝试的结果沿用模拟标记，输出不能替代实际业务人员确认。
