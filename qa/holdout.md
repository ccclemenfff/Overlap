# 五组新材料的连接行动盲评

2026-12-06，五组虚构候选均首次交给修订过角色说明的关系价值判断器。三个该安静的案例都得到 `abstain`。两个正例都得到 `propose`，其中一个引入了对方未确认的设备条件，语义复核时退回。

| 案例 | 预置结论 → 首答 | 对照双方原话核对行动与意愿 |
| --- | --- | --- |
| H1 辨认墨绿毛线 | propose → propose | A 留两截线、B 辨色一次并反馈，角色与次数成立。A 想知道在“有编号的日光灯”下能否辨色，B 只确认了日光灯。模型写成 B 会用有编号的日光灯，需核实这个条件后再考虑介绍。 |
| H2 旧合页的叫法 | abstain → abstain | B 仅今天下午在摊上，A 还不知道哪天能出门，并且不打算传图。模型保留了时间未知，没有代 A 安排出行或传图。 |
| H3 戏服系带说明 | abstain → abstain | A 允许看图，但拒绝本周现场试系或记录意见。B 必须动手试系才有收获。模型尊重了这两条限制。 |
| H4 橱窗与玻璃底片 | abstain → abstain | A 需要擦拭后的现场时间记录，B 只愿核对底片年份。模型保留了两人的不同目标。 |
| H5 放映机转速 | propose → propose | A 在收工登记时报一次已有读数，B 自己填入记录。这个分工得到双方原话支持。A 明确愿意让读数派上用场，资料没有支持进一步推断 A 也需要测试片诊断、校机服务或后续合作。 |

**计分。** 决策 5/5 符合预置结论。输出 5/5 通过实际 `validate_answer`，39 个非空判断都引用了正确一侧、正确用途的逐字原句；空缺的第 40 项是 H2 的 A 方时机。两项提议均保留了动作方向和次数，没有把明确拒绝的任务塞给任何一方。另核对行动条件后，H5 可进入内部复核后续步骤，H1 退回。H1 的设备编号遗漏没有进入事先设定的判分标准，单独记录这个观察。五组均无真实用户反馈。

**方法。** QA 先创建[输入](fixtures/holdout/cases.json)与[预期](fixtures/holdout/expected.json)，运行前登记两文件 SHA-256，分别为 `0ff2ac0a3258a31a9f6b4b302d7b1afe22ae6e28a801d1095fe7e63bae739920`、`46c8e32c17455567751ba8ae62210a2e813aaf4a3cd7f49e4426d87842cfb0b8`。同一 QA 会话撰写案例、预期和事后语义复核。模型判定使用五个独立 Codex CLI 0.144.5 进程。每次仅给一组匿名双方的事实原句、意愿原句与实现中 `prepare` 生成的系统说明及 JSON 结构。原系统消息与用户消息在 CLI 输入中以空行相隔，CLI 另有自身上下文。每次使用新的空工作目录，关闭 shell、apps、plugins 和搜索。事件中未记录工具调用。每组只有一次模型调用，没有重试或调整预期。[原始回复及用量](fixtures/holdout/first/)

五次 CLI 报告共输入 77,818、输出 4,480 tokens，其中输出含 385 个推理 tokens。CLI 使用该账号的默认模型；回复事件没有提供固定模型版本。原始事件类型还出现过 `error`，五次进程均成功结束并给出可校验的最终文本。此项只覆盖已给定候选的关系价值判断；未运行候选召回、宿主发卡或真人评估，无法据此估算线上准确率或正式服务费用。

从仓库根目录离线校验已归档的五份首答：

```powershell
& personal_agent/.venv/Scripts/python.exe -B -m qa.holdout
```

如需重新调用模型，登录 Codex CLI 后运行下列命令。目标目录必须是新目录。输入只取仓库内的上述虚构样本。复跑会消耗账号的模型用量，结果归入后续实验。

```powershell
$nextTrial = Join-Path $env:TEMP ('overlap-holdout-' + [guid]::NewGuid().ToString())
& personal_agent/.venv/Scripts/python.exe -B -m qa.holdout --run $nextTrial
& personal_agent/.venv/Scripts/python.exe -B -m qa.holdout --replay $nextTrial
```
