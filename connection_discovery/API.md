# 关系发现服务接入草案

单用户变更可通过内部 [网络候选价值评估工作器](NETWORK_REVIEW.md) 召回少量人，再读取双方对该次模型处理的授权，输出带引文和逐人意愿范围的提议，供人工复核。

仓库中的《设定》第 5、7–10、12 节规定了证据、意愿、授权和机会的含义。现有报告提示词输出五段 Markdown。总控约定尚未给出可导入的 Python 模型或 HTTP 契约。本目录的 v1 是发现服务的调用参数，正式跨模块接口待总控确定。

由持有授权的后端将个人上下文的当前版本投影为只读快照，保留线索 ID、来源、用户确认、使用限制和有效期。原报告、存储模型、聊天内容和其他用户的上下文均无需交给解析模型。服务只接收快照，在内存中完成配对。接入方应按最新授权重算，不能把旧机会视为持续授权。

## 运行

在项目根目录执行，建议 Python 3.11 或更新版本。

```powershell
python -m pip install -r connection_discovery/requirements.txt
python -m connection_discovery connection_discovery/examples/cohort.json
python -m unittest discover -s connection_discovery/tests -v
python -m uvicorn connection_discovery.api:app --host 127.0.0.1 --port 8013
```

前三条分别安装依赖、打印 UTF-8 JSON、运行测试。最后一条独立启动内部 HTTP 服务。核心 Python 函数和 CLI 只依赖 Pydantic 2。HTTP 实例提供标准 OpenAPI 文档，访问本地 /docs 即可查看完整的请求和返回模型。

```powershell
Invoke-RestMethod -Uri 'http://127.0.0.1:8013/internal/discovery/v1/evaluate' -Method Post -InFile 'connection_discovery/examples/cohort.json' -ContentType 'application/json; charset=utf-8'
```

## Python 调用

```python
from pathlib import Path
from connection_discovery import DiscoveryRequest, discover

request = DiscoveryRequest.model_validate_json(
    Path("connection_discovery/examples/cohort.json").read_bytes()
)
result = discover(request)
for op in result.opportunities:
    if op.decision == "Recommend":
        print(op.users, op.opportunity_type, op.reason_code)  # 内部调试
```

也可调用 `discover({"as_of": day, "contexts": [view_a, view_b, ...]})`。两个入口执行同一逻辑。日期按宿主选择的产品日历解释，闭区间，包含起止日。调用者必须提供评估日以便复算。每个用户在批次中恰好提供一个当前快照，至少两人。

## 输入字段

完整可执行请求见 [十人样本](examples/cohort.json)，可导入的校验模型见 [models.py](models.py)。

| 对象 | 字段及含义 |
| --- | --- |
| ContextView | user_id 是内部标识，version 是该快照的版本。policy、facts 和 invitations 必填。空数组表示资料不足。 |
| Policy | source_ref 指向当前授权设置。enabled 是总开关。excluded_scenes、excluded_topics、blocked_users 都须显式提供，空数组表示已知无限制。pause_new_through 和 pause_all_through 指定暂停结束日；pause_new_until_resume 和 pause_all_until_resume 表示等待本人恢复。 |
| 证据公共字段 | id 在该用户快照内唯一，source_ref 是可回查的私有引用。confirmed、read、match 是三个独立布尔值；已确认的记录必须带 confirmed_on。适配方仅应提交允许读取的材料。 |
| Fact | role、key、detail 标识证据作用、具体对象和经过核对的描述。method 可选，表示需求指明或供方确实能演示的可迁移方法。expires 可选，表示事实最后有效日。preview 缺省为空，有值表示由授权模块明确批准可在推荐阶段向候选对方显示的**完整字句**。 |
| Invitation | scene、topics、channel、window、detail 分别描述欢迎什么关系、围绕自己的哪些具体主题、接受何种渠道或公共场次、何时可收到建议、本人如何表达这项意愿。必须单独有来源。可提供多个备选窗口。 |

key 和 method 使用适配方已对齐的具体词表键。例如场次或可实际演示的方法，不宜填“艺术”“科技”这类大类。known 的 key 指向对方内部用户 ID。channel 必须表达兼容的线上渠道或同一组公开场次，不能放精确地址。程序不从任意文本自动判定它是否含精确位置，可信适配方负责生成合规的预览。

角色包括 interest、need、skill、help_offer、perspective、activity、explore、host、known、occasion、peer_goal。scene 可取 collaboration、advice、discussion、activity、exploration、reconnection、peer_exchange。共享具体问题、可互校的在手任务及已有活动计划应分别进入对应角色，不能用兴趣代填。对于角色、有效期、范围或否定语义未经核实的条目，适配方应保留缺失或停用该视图。推断不能写成已确认意愿。

## ConnectionOpportunity 与可见范围

HTTP POST 成功返回 200 和 `{pair_count, opportunities}`。输入缺字段、包含未知字段、重复用户、重复线索或倒置日期区间时返回 422。Python 入口抛出 ValidationError。合法但不足以介绍的资料返回正常的 Skip。私有结果与面向用户的卡片具有不同的访问范围。

| 字段 | 消费方式 |
| --- | --- |
| opportunity_id、users、opportunity_type | 稳定标识、双方 ID、场景。相同语义和角色的重复材料只产生一条机会。interest_only 和 undetermined 用于解释跳过。标识不代表联系凭证或授权。 |
| intersection、reasons、value | 内部证据原意、按双方分别撰写的理由、具体行动或预期价值。缺少行动依据时 value 为空。 |
| timing、intent_basis | 评估日、共同窗口及解释，双方各自的邀请依据。未评估或未确认的意愿为 null；暂停直至本人恢复时不编造日期。 |
| decision、reason_code | Recommend、Defer、Skip。机器原因包括 supported_now、future_window、await_resume、disabled、blocked_user、excluded、interest_only、no_basis、missing_intent、no_live_window、incompatible_channel、no_preview。 |
| evidence、uncertainty | 证据条目含 user_id、version、id、source_ref、role。模型无法确认的效果、资料缺口或尚待本人确认的事项单列。 |
| preview_for、cannot_disclose | preview_for 以**接收方** ID 为键，只含对方逐条批准的摘要。暂缓和跳过两侧均为空。cannot_disclose 记录不可披露的类别和本条机会中仅供匹配的引用，亦属内部信息。 |

推荐时可以展示的只有经宿主复核、发给当前接收方的匿名摘要。内部请求和返回都含私人资料；此路由没有终端用户鉴权，只应置于受控后端或本机开发环境。参与者不能自行提交别人的快照或取得完整判定。不要将 reasons、intent_basis、intersection 或整个 HTTP 响应透传给前端。双方分别同意后的介绍由授权模块处理。

## 已有模块接入

- 个人 Agent 已提供 `Store.engine_context(owner)` 与 `GET /api/personal-agent/discovery/context-view`。其用户核对过的 binding 投影为同一 ContextView，可以直接传给 discover。个人 Agent 单独提供的匹配授权不含推荐阶段披露授权，预览为空时服务返回 no_preview。changes_since 可作为重算触发器。
- 授权模块的 `privacy_consent.connections.generate(store)` 已调用本服务。当前适配范围为手动确认的活动、邀请以及单独授权的预览短句。它在事务中核对授权并记录依赖，参与者视图再次按接收者检查可见字段。
- 服务不合并来自不同系统的授权，不根据相似文本拼接摘要。跨模块扩展仍需把某条具体事实与针对该用途、接收者和快照的有效摘要授权绑定。在展示前检查最新版本、撤销和已处理状态。SQL、身份认证、双方接受和卡片状态由各自模块维护。
