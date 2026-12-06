# Overlap Privacy & Consent

这个 FastAPI 服务是多用户最小版的参与者入口。它用同一个 SQLite 事务检查授权、改变连接状态并构造向当前用户返回的字段。用户不能指定自己代表哪个人。发现任务从同一份授权账本取数，在进程内调用仓库的关系发现引擎。

## 运行与验证

iPhone 和 Android 浏览器可打开同一宿主的 `/pilot/`，使用独立凭证检查自己的材料、授权和连接机会。二维码生成、HTTPS、虚构资料局域网彩排及 WebKit 验收见[手机浏览器内测](PILOT.md)。

在仓库根目录执行以下命令。需要 Python 3.11 或更新版本。

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r privacy_consent/requirements.txt
.\.venv\Scripts\python -m unittest -v privacy_consent.test_privacy
.\.venv\Scripts\python -m privacy_consent create-user
.\.venv\Scripts\python -m privacy_consent create-user
.\.venv\Scripts\python -m privacy_consent serve
```

每次 `create-user` 新建一个身份并一次性输出随机令牌。数据库仅保存令牌摘要。服务默认监听 `127.0.0.1:8013`，接口文档为 `/docs`。默认数据库为 `privacy_consent/privacy.sqlite3`。指定其他路径时，在每条命令的子命令前传入相同的 `--db PATH`。双用户自动化用例会在独立的临时库中完成授权、导入、发现、接受和撤销，无需手动填充数据。

## 权限数据模型

| 表 | 数据与用途 |
| --- | --- |
| users | 账户 ID、令牌摘要。HTTP 请求仅从 Bearer 令牌解析当前账户 |
| grants | 授权 ID、所有者、来源、具体字段、权限类别、用途、受众、状态、UTC 授权及撤销时间。撤销保留记录，再授权生成新 ID |
| data | 所有者、来源、字段、值、确认时间。每个来源和字段保存当前版本 |
| opportunities | 双方、主题、状态、暂缓人、到期时间。机会 ID 为随机值 |
| dependencies | 机会与创建时获准的读取、匹配及披露记录之间的关联。保存授权 ID，不缓存私人资料或发现引擎的解释文本 |

每次授权都是一个完整元组。下表列出通用授权入口的允许组合。报告单次读取与逐条匿名预览由集成宿主单独核对。通配符、遗漏的受众及未知字段均被拒绝。

| 权限 | 用途 | 受众 | 可以选择的来源和字段 |
| --- | --- | --- | --- |
| data_access | import_context | service | manual 的 activity、invitation、summary、display_name、email、phone，或 conversation.raw、report.text |
| data_access | understand | service | conversation.raw、report.text |
| matching | discovery | service | manual.activity、manual.invitation |
| disclosure | recommendation | recommended_peer | manual.summary |
| disclosure | introduction | mutually_accepted_peer | manual.display_name、manual.email、manual.phone |

允许匹配或披露的记录可以独立授权。实际使用字段还需有效的读取授权。撤销 `import_context` 会删除该字段的已存值。理解接口另外检查 `understand`，在本机调用个人 Agent 的解析器，仅向本人返回线索类别及意愿计数。聊天及报告正文没有可用的匹配或披露权限。

## 参与者 API

下表所有请求都需要 `Authorization: Bearer <token>`，响应带有 `Cache-Control: no-store`。

| 方法和路径 | 行为 |
| --- | --- |
| GET /me | 当前身份 |
| POST /me/grants | 明确授权。请求必填 source、field、permission、purpose、audience。重复授权返回同一条有效记录 |
| GET /me/grants | 本人的授权及撤销历史 |
| DELETE /me/grants/{id} | 撤销本人的授权；重复撤销幂等 |
| PUT /me/data/{source}/{field} | 仅接受当前用户授权字段的 UTF-8 文本，最大 256 KiB。读取请求流前和存储前分别检查同一条读取授权 |
| GET /me/understanding/{source} | 解析本人的 report 或 conversation |
| GET /me/opportunities | 本人的逐条过滤结果 |
| GET /me/opportunities/{id} | 从当前参与者的角度生成机会详情 |
| POST /me/opportunities/{id}/decision | 请求体形如 `{"action":"accept"}`。支持 accept、defer、resume、reject、revoke |

例如，B 可以依次对 `manual.phone` 提交以下两份独立授权，再向 `PUT /me/data/manual/phone` 发送电话号码。第一份允许保存，第二份指定介绍时的披露受众。

```json
{"source":"manual","field":"phone","permission":"data_access","purpose":"import_context","audience":"service"}
```

```json
{"source":"manual","field":"phone","permission":"disclosure","purpose":"introduction","audience":"mutually_accepted_peer"}
```

要产生一次活动推荐，两人分别为 `activity` 和 `invitation` 授权读取及匹配。前者表示活动线索，后者独立表达近期结伴意愿。两者均接受 `reading`、`walking`、`language_exchange`。双方还需为自己的 `summary` 授权读取及推荐披露，然后提交一个预览选项。选项 `exchange`、`practice`、`learn` 对应的确切措辞见 [policy.py](./policy.py)。自由文本无法进入预览。联系方式完全可选。

填好两人的数据后，从另一个终端执行 `python -m privacy_consent discover`。任务只创建引擎评估为 Recommend 的机会。双方随后各用自己的令牌查看 `GET /me/opportunities` 并提交决定。

## 状态与双方可见性

所有状态都返回机会 ID、状态、本人所在一侧。下表列出另一侧的信息。开放预览的状态还返回行动说明、本人依据、本人邀请窗口和披露范围。

| 状态 | A 看到 | B 看到 | 转换 |
| --- | --- | --- | --- |
| Pending | B 的授权预览 | A 的授权预览 | 任一方可接受、暂缓、拒绝或撤回 |
| Accepted by A | B 的授权预览 | A 的授权预览 | B 接受才进入 Mutual Accepted；A 重复接受无效 |
| Accepted by B | B 的授权预览 | A 的授权预览 | A 接受才进入 Mutual Accepted；B 重复接受无效 |
| Mutual Accepted | B 的预览和 B 授权的介绍字段 | A 的预览和 A 授权的介绍字段 | 任一方可撤回或拒绝，授权失效和到期也会关闭披露 |
| Deferred | 无 | 无 | 仅暂缓者可以恢复；恢复后双方均须重新接受。任一方仍可拒绝或撤回 |
| Rejected | 无 | 无 | 终态 |
| Expired | 无 | 无 | 终态 |
| Revoked | 无 | 无 | 终态 |

手动活动邀请自提交起七天有效。报告邀请使用本人核对的日期窗口。机会在双方有效期的交集内开放。一个人接受两次不能代替另一个人。任一关联授权撤销或依赖字段内容发生变化，现有机会随即关闭。后来增加的介绍字段不会加入原机会。同一对用户、同一通道的同一个机会只创建一次，重复运行发现任务不会重发被拒绝或暂缓的连接。

## 接入范围

同一个服务还挂载经过认证的个人 Agent 报告工作流。已保存报告、条目匹配确认、逐条匿名预览授权、参与者决定共用同一账户和事务数据库。手动活动及已确认的报告均经真实发现引擎计算，两个通道都检查用户最新的排除。App 和 QA 的调用顺序、逐条审批请求及卡片字段见 [参与者宿主接入提案](./HOST_CONTRACT.md)。

测试结果及双用户响应样例见 [隐私测试报告](./PRIVACY_TEST_REPORT.md)。
