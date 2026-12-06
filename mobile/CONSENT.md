# 服务账号授权 · 移动端交接

设计和联调时，可把一条事实的使用分成三个独立决定。例如，用户确认「我做过双耳混音」，允许系统用这项经验寻找合作者，又同意向收到推荐的人显示「愿意分享双耳混音方面的经验。」联系方式有单独的介绍授权。用户可以只完成其中一部分。

## 从已保存的报告开始

以下函数来自 [agentApi.ts](src/agentApi.ts)。沿用普通 App 登录后设置的 Bearer 身份。请在切换账号时清空旧页面上的条目、勾选和待审批措辞。离线虚构 A/B 单独运行。

| 当前动作 | 调用及结果 |
| --- | --- |
| 查看本人画像 | `api<Profile>('/profile')`。保留当前 `version`，按稳定 `item.id` 对应句子、证据、意愿和权限。 |
| 确认事实，保留为私有 | `reviewItem(item.id, profile.version, {confirmed: true, match_allowed: false})`。返回更新后的画像。 |
| 允许用于匹配 | 用户核对用途、角色或场景后，调用 `reviewItem(item.id, profile.version, {confirmed: true, match_allowed: true, binding})`。每次采用返回的最新版本。导入和保存报告时跳过此调用。 |
| 核对可能披露的文字 | 对允许匹配的事实调用 `readPreviewProposal(item.id)`。展示返回的 `wording.text` 原句、用途（相遇推荐）与受众（收到推荐的对方）。读取提案是只读操作。 |
| 同意披露这句话 | 用户确认后，调用 `approvePreview(proposal)`，原样传回同一提案及其修订号。返回授权句柄。同一份提案重复提交返回同一个授权。 |
| 查看和撤回 | `listPreviewGrants()` 列出本人仍有效的匿名措辞授权。以 `itemId` 关联条目，调用 `revokePreview(grant)` 撤回一条。随后刷新授权与卡片。要单独停止匹配，再用本人的最新版本调用 `reviewItem` 并设置 `match_allowed: false`。 |

事实绑定示例是 `{"role":"skill","key":"binaural-mix"}`。合作邀请使用另一种绑定，例如 `{"scene":"collaboration","topics":["binaural-mix","plain-language"],"channel":"remote","window":{"start":"2026-12-06","end":"2026-12-13"}}`。时间窗由本人确认，测试使用相对当天的窗口。邀请表达本人的意愿，匿名措辞提案只适用于事实。保留「暂不授权」路径。遇到尚未解释清楚的强排除或「仅限」条件，服务端会暂停发现，直到本人澄清。

匿名提案目前使用已审核的主题词与角色模板。例如双耳混音、易读文案、公共播报纠错、阅读、散步、语言交流，配合需求、技能、活动、观点等角色。遇到没有模板的条目，应提示该项暂时无法生成匿名措辞，保留原文供本人阅读。服务端词表及路由细节见[宿主契约](../privacy_consent/HOST_CONTRACT.md)。

## 从双方确认到撤回

可信后台使用同一数据库执行 `create-user` 建号和 `discover` 发现机会。客户端刷新 `GET /me/opportunities` 或详情。两人各自看到同一机会 ID 的本人视图。相遇页已有接受、暂缓、恢复与拒绝操作。只有双方均接受时，才读取服务端此刻返回的 `introduction`；没有获准的介绍字段时为空对象。仅展示服务端批准的字段。

三种撤回影响的对象不同。撤回单句匿名授权会关闭依赖该句的机会，双方下次读取时收起旧摘要与名片。对单次相遇提交 `POST /me/opportunities/{id}/decision`、动作 `revoke`，作用范围是这次相遇。撤回整份报告的读取许可会删除该报告及条目，需单独说明影响。单句撤回应使用 `listPreviewGrants()` 返回的句柄。

## 中断与并发

- `AgentHttpError.status` 为 401 时重新登录；404 表示当前身份或条目状态下无法访问；409 表示版本或措辞已改变；422 表示绑定不合法或缺少匿名措辞模板。重新登录或发生冲突后，重新读取画像、授权和提案，并让用户核对最新内容。
- 写请求超时后，先从服务端读取当前状态。提案与撤回句柄绑定到本次登录，切换账号后需重新获取。关闭卡片以新响应为准，勿保留上次渲染的介绍字段。

## 验收边界

在仓库根目录使用已安装个人 Agent 依赖的 Python 与已安装移动端依赖的 Node，运行 `python -m unittest -v qa.test_mobile_consent privacy_consent.test_host_http`。临时 SQLite 库中的两个空账号分别导入虚构报告，经本地规则解析，依次确认匹配、批准措辞、发现同一卡、单方与双方接受、撤回授权。测试通过真实 HTTP 调用移动端客户端，覆盖跨账号读取和撤回被拒绝、过期版本、重复批准和撤回后双方卡片失效。

2026-12-06 此项与 `mobile/` 下的 `npm run typecheck` 均已通过。报告编辑回归 `python -m qa.run_mobile` 也已通过，包括取消勾选后再做两次修正、保存重开。新增的逐项授权函数待接入界面；实体 iPhone、实体 Android 和远程模型留待独立验收。此前 Android 模拟器记录见[移动端运行说明](README.md)。
