---
name: app-script-build
description: 从已发布 Android P0 和本次探索原件生成固定 Python 脚本。Use for 工程复核、编写脚本、逐步调试或固化通过的探索。 Inspect exact release assets and freeze the reviewed exploration steps into one debuggable script.
---

从交接和探索结果取得 root、review_id、整数 version、探索 attempt。在工作台「脚本与回放」选择「逐步复核并固化」，或使用项目入口。

1. 使用 action 为 inspect 的请求。逐步核对动作、输入、业务预期、控件、等待、实际值和两份现场树，记录该步如何证明业务预期。
2. 发现证据缺口回探索，预期变更回双评审。模拟材料记录为模拟工程复核。
3. 在同一请求中将 action 设为 freeze，填写 approvals 字符串数组并原样附上 inspect 返回的 reviewed_bindings（取自 result.bindings）。保存返回的 script、manifest 和 SHA-256。调试可用 python -m pdb 加固定脚本路径及 --confirm-start。

示例请求：`{"action":"inspect","root":"runs/demo","review_id":"case-1","version":1,"attempt":"exploration-1"}`。替换为实际标识。

## Validation

运行 `python -m p0 invoke app-script-build --request request.json`。隔离回归使用 `python -B -m unittest discover -s tests -p test_published_replay.py`。

## Safety

仅使用本试点已发布的用例和绑定的数据。入口返回 invalid 时核对提示及本次材料。
