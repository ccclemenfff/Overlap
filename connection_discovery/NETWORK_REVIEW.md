# 从单人变更到候选价值评估

`network_review` 接收当天一批已授权的 `DiscoveryRequest` 快照和一个触发人，可以返回零个提议。宿主可在同一不可变快照上复用 `ReviewIndex(request)`。授权、画像版本或日期变化时丢弃旧索引。实验只向内部评审者返回结果。

### 从检索到判断

1. 为本人已确认且可读取、可匹配的事实找到自己的同主题邀约。保留今天开放的窗口，用场景、渠道和互补角色建索引。两个人的主题词可以不同。目前覆盖答疑、讨论、活动、探索和同侪交换；重连需核验双方过往关系，协作需验证双向能力，两类继续使用原有引擎。
2. 一个触发人只访问相关桶，轮换各条线索，默认最多查看 24 条候选记录，硬上限 128。每次访问都计入预算，包括屏蔽、重复和同一人。双方的排除主题和屏蔽在编码前检查，再用本地固定版 BGE 比较授权事实与邀约原句。每个候选人保留最高分的一个行动场景。默认前 2 名进入评估，硬上限 3。相似度仅供后台复盘。
3. 入围后按 `case_id` 查找双方的模型处理授权。缺少任一方针对当前对方、版本、证据内容、模型、批次的授权，该对的模型请求为零。每人只提供一项事实和对应的一项邀约。模型须逐人解释收益、意愿、时机和新增负担，输出 `propose` 或 `abstain`。逐字引用由本地核验。已有用户确认、披露和发卡入口继续独立工作。[模型契约](LLM_JUDGE.md)

### 复验

在仓库根目录，使用安装了 Pydantic 2、httpx 及[固定本地 BGE 依赖与权重](SEMANTIC_SHADOW.md)的 Python。以下只生成当天的虚构资料，并运行本地检索。

```powershell
$snapshot = Join-Path $env:TEMP "overlap-network-fiction.json"
$ranked = Join-Path $env:TEMP "overlap-network-ranked.json"
python -m connection_discovery.examples.judge.network_fixture $snapshot
python -X utf8 -m connection_discovery.network_review $snapshot --trigger paper --run-id smoke |
    Set-Content -Encoding utf8 $ranked
Get-Content -Encoding utf8 $ranked
python -m unittest -v connection_discovery.tests.test_network_review
```

真实宿主从自己的当前授权存储提供 `ModelGrant[]`。下面的样例发证器只为上面当天生成的原样虚构材料构建授权，不能用于真实账户。以自有的本机 OpenAI 兼容服务为例，把端点与模型名换成实际配置。保留 `--dry-run` 可检查授权是否就绪，去掉它才发请求。

```powershell
$grants = Join-Path $env:TEMP "overlap-network-fiction-grants.json"
$endpoint = "http://127.0.0.1:1234/v1"
$model = "your-local-model"
python -m connection_discovery.examples.judge.network_fixture $grants --for-ranked $ranked --endpoint $endpoint --model $model
python -m connection_discovery.network_review $snapshot --trigger paper --run-id smoke --grants $grants --endpoint $endpoint --model $model --dry-run
```

### 输出与限制

`candidates` 保留候选人、本次机会标识、双方证据 ID 和排序分。`cases` 按相同顺序返回判断、证据引用或跳过原因。`metrics` 单列此次检索访问的行数、编码次数、相似度比较次数、入围前的不重复人数、实际提交的消息字节和按内置 HTTP 上限计算的生成 token 预算；`calls_attempted` 包含请求失败的尝试。金额要用实际供应商账单核对。宿主需控制跨触发调用的预算、重复任务及撤权后的重新读取。

索引构建会读取本次提供的人群快照；每次触发的预算约束检索和模型调用，未测量大型持久化索引的吞吐。热门桶可用 `--offset` 轮转抽取起点，但截断可能漏人。每人这里只保留一项事实和一项邀约，无法据此判断更复杂的多线索机会。含过长摘录、超出主题数限制的条目不送模型。

### 虚构的散步折页实验

本次在本地运行 BGE。只提供折页作者的账户标识，从 4 个账户中扫描 3 行，执行 3 次编码、2 次相似度比较。一个屏蔽了该作者的账户在编码前排除。档案编目者排第 1（0.63929），愿意试读路线的指引测试者排第 2（0.62521）。两名入围者的事实都与作者使用不同的主题键。[虚构输入](examples/judge/network_fixture.py)

初次模型评审向两个独立的 Codex CLI 会话分别输入实际拼装的匿名 JSON 和当时的判断说明，关闭 shell 与 apps，使用空临时目录。两份回复通过本地原句引用校验。模型放弃了只愿核对出版年份的编目者；对愿意试读的人提出“互相试读，各自标出”，给折页作者加了未承诺的任务。这条提议在人工复查时退回。两次 CLI 产生的输出 token 分别为 567 和 604，含 CLI 自身上下文的输入合计 30,816 tokens。另有两次调试调用，因为事件过滤过严丢弃了结果。[原判断、引用、人工退回原因及用量](examples/judge/network-pilot-before.json)

随后增加提议中逐人写清动作方向和次数的要求，内部 `propose` 另列双方获准给模型的完整意愿原句及 `needs_human_review`。只对刚才失败的试读者重新授予本次虚构实验的许可并调用模型一次，得到“B 今天午休试读 A 的现有折页一次并回给 A；A 接收标注”。该轮输出 561 tokens。它是对已见失败的定向复验，仍需用未见材料、独立评阅和本人判断评估是否能推广。这些 CLI 计算仅处理自编虚构文本，账务与正式 API 分开，真实参与者未收到任何卡片。[定向复验和双方完整意愿](examples/judge/network-pilot-recheck.json)
