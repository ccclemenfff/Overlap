# Overlap

Overlap 根据用户授权的个人上下文发现值得认识或重新联系的机会。当前处于黑客松 MVP 的核心机制验证阶段。报告导入与修正、合作机会的生成、双向接受和撤权已有集成验收记录。

使用手机的同事可从[移动端运行说明](mobile/README.md)启动 App，对接真实账号时使用[参与者宿主契约](privacy_consent/HOST_CONTRACT.md)。每个已测场景、复跑命令及仍未通过的环节见[产品验收记录](qa/README.md)。现场观众可用[免安装演示](https://overlap-encounter-demo.agilecurl9.chatgpt.site)在自己的浏览器中切换两位虚构角色。

## 产品与输入

私有参与者内测另有手机浏览器入口 `/pilot/`，每人使用自己的凭证。当前可在同一 Wi-Fi 用虚构材料彩排；异地导入本人真实材料需要受信任的 HTTPS 宿主。两账号的 WebKit 自动化走完了截图、选择保存、单独授权、双方接受与私下反馈。实体 iPhone 验收待完成。[启动、二维码和内测流程](privacy_consent/PILOT.md)

- 产品原则、数据用途和双方确认规则见[项目设定](设定.md)。手机 App 采用 Expo、React Native 和 TypeScript。
- 已有[最终版提示词](prompt/个人上下文报告生成.md)供用户在自己的 AI 环境运行，生成可导入的五段中文 Markdown 报告。
- 报告包含资料范围、你目前对我的理解、有依据的个人线索、我期待的连接、信息使用边界。每条线索保留内容、依据类型、来源线索和适用时间。
- 用户也可带来一段关于自己的外部 AI 描述，粘贴文字、选文本文件或选 PNG、JPEG、静态 WebP 图片。手机先展示原图，本人同意后才发送给个人 Agent 服务做离线文字识别。本人可缩短摘录、核对说话人，只选认可的句子保存。匹配意愿和披露许可需另行表达。

公开帖子仅用于离线研究。本次用 85 张归档原图和 41 篇整帖测试格式、转写与说话人处理。15 篇整帖各产生超过 50 条待核对文字，首次体验宜让用户先选一段再导入。详见[研究样本回放、分母和局限](qa/research_replay.md)。

## 首条链路分工

| 会话 | 目录 | 本阶段交付 |
| --- | --- | --- |
| Personal Agent 模块 | [personal_agent](personal_agent/) | 报告解析、证据关联、草稿修正、选择保存与版本回读 |
| APP 交互 | [mobile](mobile/) | 真机粘贴和选文件、本地预览、解析授权、逐句与整体修正、回读展示 |
| 测试与集成验收 | [qa](qa/) | 以虚构报告验证真实接口、错误与取消、恢复和授权边界，并区分原生实测与接口测试 |
| 项目总控 | 仓库根目录 | 对齐接口、同步 GitHub、核对验收证据 |

关系发现与双向确认分别由 [connection_discovery](connection_discovery/) 和 [privacy_consent](privacy_consent/) 负责。

## 网络级关系发现与正式发卡

[RDE 架构与接口提案](connection_discovery/NETWORK_RDE_PROPOSAL.md)描述根据用户变化或机会窗口召回候选的目标。Personal Agent 持有画像和社交意愿，隐私与授权宿主持有字段授权、参与者状态和最终披露权。现有批量评估接口用于小批次回放与召回对照。真实宿主已在业务事务内按账户合并待重评信号，后台读取、条件确认和迁移行为见[宿主契约](privacy_consent/HOST_CONTRACT.md)。按窗口定时唤醒和切换正式发卡入口仍待验证。

现可运行[离线候选召回实验](connection_discovery/SHADOW_RECALL.md)，比较一次用户变化在不同扫描预算下会找到或漏掉哪些机会。正式发卡仍走授权宿主的发现任务。手机界面可按[真实账号授权客户端交接](mobile/CONSENT.md)对接逐项核对、批准与撤回。

正式关系发现使用本地规则。个人 Agent 可按需调用模型理解报告和修正。另有[本地语义召回实验](connection_discovery/semantic_shadow.py)，用固定版本中文向量模型在虚构数据中找候选。在[独立 QA 样本](qa/SEMANTIC_RECALL.md)的旧照案例中，目标在两个检索方向分别排第 2、第 1，简单词面检索均排第 1。实验不改写双方证据，也不生成参与者卡片。[可复核的排名结果](connection_discovery/examples/semantic_recall/qa-results.json)

候选进入[模型价值评估](connection_discovery/LLM_JUDGE.md)时，模型需要引用双方各自的依据，说明行动、意愿、时机与可能增加的负担，也可以建议保持安静。能否把某段材料交给本次模型处理，和能否向另一位参与者披露，要分别核验。虚构数据上识别出一个机会，只记入工程验证。

以一个账户触发检索，再让入围者进入评估的[工作器与复验命令](connection_discovery/NETWORK_REVIEW.md)可独立运行。它会记录扫描量、候选数、模型请求次数和预算，用于检验筛选是否漏人、提议有没有替参与者增加任务。

真实宿主还提供一个需要显式启用的[人工复核 AI 发卡试点](privacy_consent/REVIEWED_DELIVERY.md)。每人分别批准指定的证据和本地模型用途，运营者核对提议后才可发布。普通发现任务继续执行规则。[未见案例评估](qa/holdout.md)和[校园生活交集展示](qa/校园展示选案.md)分别记录模型判断质量与展示故事，两者有各自的验证范围。

## 手机与个人 Agent 的联调约定

以下路径相对于 `/api/personal-agent`。完整报告沿用 Markdown，外部画像通过相同草稿流程逐句核对。

| 操作 | 接口 | 关键字段 |
| --- | --- | --- |
| 读取自己的上下文 | GET `/profile` | 版本、条目、句子、报告元数据、模型可用状态 |
| 从截图提取可编辑文字 | POST `/reports/screenshot-text?read_allowed=true` | PNG、JPEG 或静态 WebP 原始字节，返回 `text` |
| 解析已检查的报告 | POST `/reports/preview` | `version, text, read_allowed, use_model`，可带 `filename, source_label` |
| 检查外部画像摘录 | POST `/reports/preview` | 加 `input_kind=external_profile`、`source_medium=text/screenshot`，`use_model=false` |
| 修正草稿 | POST `/reports/{draft_id}/feedback` | `text, use_model`，局部评论另带 `target_id` |
| 放弃草稿 | DELETE `/reports/{draft_id}` | 当前用户的草稿标识 |
| 确认保存 | POST `/commit` | `draft_id, selected`，后者是被确认保存的条目标识 |

解析与修正返回供检查的草稿，包括版本、候选修改、带条目标识的句子和私有报告元数据。遇到歧义时返回澄清问题。手机保留现有草稿供用户继续修改。确认保存后重新打开个人 Agent，应能读取同一版本及其来源、证据和适用时间。

本地预览发生在网络传输前。用户授权读取后才提交解析。使用远程模型时，由 App 告知传输用途。报告中的授权声明作为原文保留，实际匹配和披露权限分别管理。测试时应验证导入、评论和保存均不会隐式提升权限。
