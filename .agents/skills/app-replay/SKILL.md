---
name: app-replay
description: 执行已发布 Android P0 固定脚本的无模型独立回放。Use for 正向回放、单步错误预期对照或从起点重新读数。 Run a published fixed script with fresh device observations and rebuild the isolated positive or negative control report.
---

从固化发布读取试点 root、review_id、整数 version。核实恢复办法、角色和数据，从约定起点开始。工作台选择「正向回放」或「错误预期对照」。

1. 已恢复并核对起点后传 confirmed 为 true。示例：`{"root":"runs/demo","review_id":"case-1","version":1,"confirmed":true}`。替换为实际身份。执行结果的 report 指向原件，html 指向业务分支的离线报告。
2. 在全新起点执行对照时添加 override 数组，如 `[1,"错误编号"]`。核对同一脚本摘要、独立尝试编号和两份报告，确认 control_outcome 为 detected 后报告检出。
3. 若状态为 pending，查看本次 reason 和步骤实际读值，回准备或观察环节。模拟发布使用模拟设备，真实设备运行须有现场授权。

## Validation

查阅历史清单时给本入口提交 `{"action":"inspect_manifest","manifest":"<清单绝对路径>"}`。返回用例身份、版本、清单格式和同目录固定脚本的 SHA-256。此操作仅读取文件。

运行 `python -m p0 invoke app-replay --request request.json`。隔离回归使用 `python -B -m unittest discover -s tests -p test_published_replay.py`。

## Safety

仅使用本试点已发布的用例和绑定的数据。入口返回 invalid 时核对提示及本次材料。
