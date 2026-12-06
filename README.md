# Overlap

Overlap 根据用户授权的个人上下文发现值得认识或重新联系的机会。当前优先打通手机上的报告导入、检查、个人理解修正和确认保存。

## 产品与输入

- 产品原则、数据用途和双方确认规则见[项目设定](设定.md)。手机 App 采用 Expo、React Native 和 TypeScript。
- 已有[最终版提示词](提示词/个人上下文报告生成.md)供用户在自己的 AI 环境运行。导入对象是用户检查过的五段中文 Markdown 报告。
- 报告包含资料范围、你目前对我的理解、有依据的个人线索、我期待的连接、信息使用边界。每条线索保留内容、依据类型、来源线索和适用时间。

## 首条链路分工

| 会话 | 目录 | 本阶段交付 |
| --- | --- | --- |
| Personal Agent 模块 | [personal_agent](personal_agent/) | 报告解析、证据关联、草稿修正、确认保存和版本恢复 |
| APP 交互 | [mobile](mobile/) | 真机粘贴和选文件、本地预览、解析授权、逐句与整体修正、回读展示 |
| 测试与集成验收 | [qa](qa/) | 以虚构报告验证真实接口、错误与取消、恢复和授权边界，并区分原生实测与接口测试 |
| 项目总控 | 仓库根目录 | 对齐接口、同步 GitHub、核对验收证据 |

关系发现与双向确认分别由 [connection_discovery](connection_discovery/) 和 [privacy_consent](privacy_consent/) 负责。

## 手机与个人 Agent 的联调约定

以下路径相对于 `/api/personal-agent`。这是 App 与 Agent 间的接口约定，外部报告保持 Markdown。

| 操作 | 接口 | 关键字段 |
| --- | --- | --- |
| 读取自己的上下文 | GET `/profile` | 版本、条目、句子、报告元数据、模型可用状态 |
| 解析已检查的报告 | POST `/reports/preview` | `version, text, read_allowed, use_model`，可带 `filename, source_label` |
| 修正草稿 | POST `/reports/{draft_id}/feedback` | `text, use_model`，局部评论另带 `target_id` |
| 放弃草稿 | DELETE `/reports/{draft_id}` | 当前用户的草稿标识 |
| 确认保存 | POST `/commit` | `draft_id, selected`，后者是被确认保存的条目标识 |

解析与修正返回供检查的草稿，包括版本、候选修改、带条目标识的句子和私有报告元数据。遇到歧义时返回澄清问题。手机保留现有草稿供用户继续修改。确认保存后重新打开个人 Agent，应能读取同一版本及其来源、证据和适用时间。

本地预览发生在网络传输前。用户授权读取后才提交解析。使用远程模型时，由 App 告知传输用途。报告中的授权声明作为原文保留，实际匹配和披露权限分别管理。测试时应验证导入、评论和保存均不会隐式提升权限。
