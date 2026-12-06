# 从个人理解到逐条匿名摘要

## 已实现的 Agent 接口

宿主从 Bearer 认证取得账户 ID，并将同一个 ID 传给个人 Agent 和隐私模块。每个账户有独立的整数版本序列，从 0 开始。草稿修正不递增已发布的版本。HTTP 返回的 `ContextView.user_id` 为账户 ID，`ContextView.version` 为 `v` 加该整数。引擎的 `facts / invitations / policy` 字段沿用现有模型。

| 内部调用 | 返回与用途 |
| --- | --- |
| `AgentStore.discovery_snapshot(owner)` | 在同一个数据库读事务中读取当前 `view`、整数 `version`、`fact_versions`、`unresolved_restriction` |
| `AgentStore.discovery_snapshot_in(db, owner)` | 在宿主已经打开的同库事务中读取以上内容，可与账本检查、发布或接受操作共用事务 |
| `snapshot.fact_versions[fact.id]` | 这一条事实最近一次发布、修改或核对时的整数版本。不同条目可对应不同修订号 |
| `snapshot.with_previews({item_id: approved_text})` | 把隐私模块本次核验通过的文本放入对应 `Fact.preview`。仅合并快照中符合条件的事实，其他条目默认无摘要 |
| `Store.changes_since(owner, after)` | 按升序返回 `{version, item_ids, reevaluate_user: true}`。游标与所有者绑定；删除事件也可触发重评 |

`unresolved_restriction` 表示存在目前无法完整执行的硬限制。宿主把手工活动与报告合并时，这个标志要求暂停该用户的候选。即使没有任何可匹配事实，已经投影的 `excluded_topics / excluded_scenes / blocked_users` 和暂停规则仍须用于手工活动。单凭 `facts=[]` 无法判断用户是否有排除条件。

## 逐条披露的最小约定

参与者写操作由隐私服务提供。以下路径已通过本地集成宿主验证，可用公开文案由隐私模块维护。

| 用户动作 | 请求与结果 |
| --- | --- |
| 查看某条事实的拟披露文字 | `GET /me/items/{item_id}/preview` 返回确切的 `text, revision, purpose, audience`。此时授权状态保持原值 |
| 明确批准该文字 | 用户看过具体文字、用途及受众后，用 `PUT /me/items/{item_id}/preview` 提交上述四个字段。隐私服务在事务内重新读取该条目并核对，匹配后写入本账户的披露授权，返回可用于撤销的授权 ID |
| 撤销 | 向隐私服务发送 `DELETE /me/grants/{grant_id}`。下次投影必须没有该摘要，已经依赖它的机会也需要失效或重新评估 |

此场景的权限为 `disclosure`，用途为 `recommendation`，受众为 `recommended_peer`。批准绑定到账户、条目、该条目修订号和确切文字。报告中的权限声明和手工通用摘要均不替代这个动作。改动其他条目只改变用户版本；改动这条事实、取消匹配或删除它，会使原批准无法再通过修订或资格检查。隐私侧主动撤回授权也可在 Agent 版本未变化时生效。

## 运行时读取与撤销

隐私模块的 `proposal / approve / live_previews` 负责提出文案、核验用户操作及查询有效授权。[宿主适配](../privacy_consent/agent_host.py)

同库读法如下，数据库连接由隐私宿主的事务提供。机会读回或决定时，可传 `oid` 进一步限定本次机会实际依赖的授权。

```python
snapshot = AgentStore.discovery_snapshot_in(db, owner)
approved = live_previews(db, owner, snapshot, oid=oid)
view = snapshot.with_previews({key: row["text"] for key, row in approved.items()})
```

独立 FastAPI 路由支持 `get_approved_previews(owner, snapshot)` 依赖注入，并向存储层传递 `expected_version=snapshot.version`，版本已变化时返回 409。集成宿主的同路径路由调用 `ParticipantAgent.engine_context(owner)`，在同一事务内核对授权、条目版本与上下文。机会发布、读取和接受时都要核验实时授权；只轮询 Agent 的版本无法发现隐私账本中的撤销。以上内部信息只供可信后端使用。

## 本轮联调证据

使用临时 SQLite 库、两名虚构账户及本机 TCP 端口启动隐私模块的实际 FastAPI 宿主。经 HTTP 走通报告保存、逐条匹配授权、查看摘要、主动批准、读取投影和撤销。测试确认查看拟用文案后授权表仍为空，另一账户查询同一条目返回 404，篡改文案返回 409，撤销后 `Fact.preview` 为空。保持条目 ID 修正事实、再次允许匹配后，重放旧修订号也返回 409。该联调检查至发现输入，机会生成和双向确认由 QA 的跨模块用例覆盖。

## 模型验收环境

2026-12-06 经用户启动的集成宿主，以临时账户和虚构材料实测平台 DeepSeek。单条报告约 4 秒生成有逐字依据的长期事实。局部评论约 10 秒保留原经历并新增近期社交意愿，但该次结果未输出明确排除科研合作的意愿。三条线索的报告曾返回 502，重试后提取了两条事实，略去了待核实的策展推测。另一次评论也返回 502，原服务未区分上游状态及结构校验，具体原因未定位。所有测试均止于预览并清理临时账户和草稿。

已增加显式否定推荐的回归用例，并区分上游 HTTP 状态、网络、超时和结构校验错误。本地回归通过，这些改动在宿主重启后才会用于真实请求。

