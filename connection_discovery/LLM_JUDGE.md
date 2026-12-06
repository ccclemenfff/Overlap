# 候选行动的模型判断实验

网络召回给出一对候选人后，研究者可以用这个入口检查一个具体场景。模型可提出一个双方都能采取的小行动（`propose`），也可以判断当前没有合适行动（`abstain`）。返回值仅供内部评审。正式引擎的 Recommend / Defer / Skip、个人画像与发卡流程都由原入口处理。

## 在项目根目录复验

使用 Python 3.11+ 和 Pydantic 2。HTTP 适配和本机 HTTP 测试另需 httpx。以下 PowerShell 命令生成当天有效的虚构样例，输出双方授权均绑定本机回环地址。

```powershell
python -m connection_discovery.llm_judge --schema
$judgeInput = Join-Path ([System.IO.Path]::GetTempPath()) "overlap-judge-smoke.json"
python -c "import json,sys; from pathlib import Path; from connection_discovery.examples.judge.make_smoke import example; Path(sys.argv[1]).write_text(json.dumps(example(), ensure_ascii=False), encoding='utf-8')" $judgeInput
python -m connection_discovery.llm_judge $judgeInput
python -m connection_discovery.llm_judge $judgeInput --endpoint http://127.0.0.1:8765/v1 --model judge-smoke --dry-run
python -m unittest -v connection_discovery.tests.test_llm_judge
```

前两次批次执行分别返回 `not_configured`、`ready`，两次的 `calls_attempted` 都为 0。测试中的 HTTP 服务只监听回环地址，按脚本回应。样例中的折页编辑想找出站名从哪里开始被误读，另一人正在比较不同版式，两人分别说明能投入什么。这组材料专为本实验编写。

## 宿主接口

- 调用 `judge(Batch.model_validate(data), processor, *, send=..., dry_run=False)`。每个 case 指定两份授权快照、场景和涉及的话题。宿主提供已确认的最少摘录、完整的当前排除设置，以及仍有效的模型处理授权。入口不检索原始聊天或个人报告。
- 每份摘录带本人标识所在的一侧、来源引用、确认日期、读取和匹配许可、类别与话题。模型授权另行限定用途、本次运行、case、本人、对方、本人快照版本、处理端点、模型、有效期和逐条内容摘要。摘要为去掉首尾空白后的正文按 UTF-8 编码所得的 SHA-256，小写十六进制。更换模型或端点需要对应授权。宿主负责核验身份、版本、撤销和话题标注，入口消费这些可信快照。
- 在调用前检查双方禁配、屏蔽、排除、暂停与授权。缺少双边旧识证明时，暂停认识新人也会阻断。仅当每方至少具备可用事实和本人意愿证据，才将筛过的正文、临时引用、类别、场景与判断日期发给模型。正文自身可能含身份信息，宿主在授予模型处理许可前须选定适当摘录。
- 内置适配向显式指定的 OpenAI 兼容端点提交 JSON，使用 HTTPS 或本机 HTTP，无环境凭证、代理或重定向。需要凭证的宿主可注入 `send(processor, messages) -> str`，由适配方在同一授权端点和模型下返回 JSON 正文，遵守同样的请求和生成预算。传输失败可抛出 `ProviderError`。
- 每批 1–3 个 case，每个合规 case 最多请求一次，无重试。每人最多 8 段，每段最多 360 字符。CLI 输入限 128 KiB；每次消息限 16 KiB，生成上限 1,600 tokens，响应限 32 KiB。这些是单次调用预算，跨批配额由宿主管理。

## 评审结果

每个结果带 `case_id` 和 `status`。只有成功解析且通过校验的模型回答才带 `judgment` 和 `citations`。判断包含总体理由、具体行动，以及双方各自的价值、本人意愿、时机、新增准备或出行等负担、可行性与未知项。提议要求双方的四项判断皆非空，且各自可行；放弃时行动为空，可以保留有依据的部分判断。每个引用能在本地映射回本人、快照版本、证据 ID 和来源。模型回复及证据映射都仅供内部使用，阅读、匹配和模型处理许可不产生卡片披露许可。

策略阻断返回 `disabled_or_blocked`、`excluded` 或 `paused`。授权不足、证据不足或消息超限分别返回 `no_current_model_grant`、`insufficient_authorized_evidence`、`input_budget`，均为零调用。发送失败及输出校验失败分别返回 `provider_error` 和 `invalid_model_output`，不计作模型主动放弃。

独立 smoke 验证请求边界、提议与放弃两条路径、逐人引用及逐字引文。后续单人触发的工作器已经跑过真实模型的虚构材料盲评，出现过引文正确、却把提供折页的人也写成试读者的错误。见[检索、判断与定向复验记录](NETWORK_REVIEW.md)。
