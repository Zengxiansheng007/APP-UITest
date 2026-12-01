# CR-20261202-005 · Android 双原件转写

| 项目 | 记录 |
|---|---|
| 基线 | 4db133e |
| 作者 | Codex |
| 来源 | Android P0 v1.1 #5 |
| 变更位置 | SKILL.md 手机手录、公开 CLI |
| 影响 | core-skill-md、downstream-and-handoff |
| 状态 | 模拟验证通过 |

原版技能只解释电脑操作和手写输入。增加同次两件原件的最小请求、Codex 从视频核对现场的方法、来源缺失的处理及分目标交接字段。真实口令和验证码排除在录制边界之外，例子使用虚构的 SIM-A001 订单。

`python -m unittest discover -s tests -p test_pair_author.py` 验证单目标、双目标前置引用、Codex 按帧补充观察、推断分段后缺规则待澄清及独立 Inspector 代码的来源提示。技能文档与新增示例未包含凭据。真机时钟精度、APK 业务现场及业务人员评审延期。
