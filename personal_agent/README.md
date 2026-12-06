# Overlap 个人 Agent

个人 Agent 持有私有上下文、逐句描述、证据、修改提案及版本记录。模块负责输出经过确认和匹配授权的视图，并记录需重新评估的上下文变更。连接机会的计算与披露由相应模块处理。

## 本地运行

从仓库根目录运行，使用 Python 3.11+。HTTP 服务供手机 App 使用。可选的浏览器核对页需要 Node 22.12+。

```powershell
python -m venv personal_agent/.venv
personal_agent/.venv/Scripts/python.exe -m pip install -r personal_agent/requirements.txt
personal_agent/.venv/Scripts/python.exe -m uvicorn personal_agent.api:app --host 127.0.0.1 --port 8765
```

- Android USB 调试设备执行 `adb reverse tcp:8765 tcp:8765`，手机沿用 App 默认地址 `http://127.0.0.1:8765`。接口文档位于 `/docs`。此启动器服务本机的单一用户；多用户宿主挂载 `api.router`，注册 `api.register_errors(app)`，通过 `get_owner` 注入认证所得的用户标识。
- 浏览器核对页先在 `personal_agent/web` 执行 `npm ci` 和 `npm run build`，随后打开上述地址。手机原生端可以直接调用 API。
- 本地存储使用 SQLite，默认文件为 `personal_agent/.state/agent.sqlite3`，可用 `OVERLAP_AGENT_DB` 指定。项目级数据库接入留在存储层。
- 本地解析可离线运行。设置 `OVERLAP_AGENT_MODEL`、`OVERLAP_AGENT_BASE_URL`（默认 OpenAI 的 v1 地址）和服务商所需的 `OVERLAP_AGENT_API_KEY` 后，可以逐次选择模型解析。模型接口需支持 Chat Completions 的 JSON object 响应。导入时发送候选语句及来源提示，修改时发送当前相关描述与评论。解析失败保留现有版本，并返回错误。

## 平台接入 DeepSeek

部署人员在后端设置 `OVERLAP_DEEPSEEK_API_KEY`。默认调用 DeepSeek 官方的 `deepseek-flash`，App 获取服务可用状态，用户授权处理材料即可使用。手机安装包和浏览器代码仅连接 Overlap 后端。既有 `OVERLAP_AGENT_MODEL / OVERLAP_AGENT_BASE_URL` 自定义配置优先，使用独立的 `OVERLAP_AGENT_API_KEY`。

本机联调时，在仓库根目录的 PowerShell 输入以下命令。密钥在提示符内输入，仅用于当前终端及其启动的后端进程。先停止占用同一端口的旧后端，再启动服务。

```powershell
$env:OVERLAP_DEEPSEEK_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'DeepSeek API Key' -AsSecureString)).Password
.\personal_agent\.venv\Scripts\python.exe -m privacy_consent serve --port 8765
```

正式部署时，将同名变量设为后端托管服务的 secret，再重启后端实例。测试时可导入一份虚构报告，检查草稿中的 `report.method` 是否为 `model`。[DeepSeek 官方接入文档](https://api-docs.deepseek.com/)

## 手机端与模块接口

下列路径相对于 `/api/personal-agent`。正式手机端报告契约见[项目说明](../README.md)。

| 操作 | 方法与路径 | 行为 |
| --- | --- | --- |
| 读取个人理解 | GET `/profile` | 当前版本、自然语言描述、可评论句子、条目、报告元数据 |
| 检查报告 | POST `/reports/preview` | 传入 `version, text, read_allowed: true, use_model`，可传 `filename, source_label`。返回 `draft_id, version, changes, sentences, report` |
| 修改未发布的报告 | POST `/reports/{draft_id}/feedback` | 传入 `text, use_model`，点选句子时附 `target_id`。采用响应中的新草稿 ID。若返回 `question`，客户端保留旧草稿供继续编辑 |
| 放弃报告草稿 | DELETE `/reports/{draft_id}` | 返回 204 |
| 导入通用文本 | POST `/imports/preview` | 传入 `version, text, source, use_model`。来源取 `report / conversation / supplement` |
| 从文件生成预览 | POST `/imports/file` | 请求体为 UTF-8 文件字节，查询参数为 `filename, source, version, use_model`；支持 .md、.markdown、.txt，上限 256 KiB |
| 修正已保存的描述 | POST `/feedback/preview` | 传入 `version, text`，可附 `target_id, use_model`。无目标时作用于整体 |
| 保存选定修改 | POST `/commit` | 传入 `draft_id, selected`，后者为要应用的条目 ID 数组。一次事务保存一个新版本 |
| 核对和授权 | PUT `/items/{id}/review` | 传入 `version, confirmed, match_allowed`，可附发现参数 `binding` |
| 查看修改记录 | GET `/versions` | 含前后内容、条目标识、类型、来源、UTC 时间及确认状态；删除后仅保留已清除标记与操作元数据 |

草稿属于单一用户、基于一个已知版本，有效期为 30 分钟。读取历史、从草稿返回、处理澄清均可保持已发布版本稳定。每次草稿修正使旧 ID 失效。保存后，同一用户基于旧版本的提交返回 409。客户端应重新读取当前版本；输入校验失败返回 422，模型服务失败返回 502。

五段式报告优先从四列线索生成逐句理解，将资料范围和三项授权声明原文保存在报告元数据。自由格式的 Markdown 和纯文本也可导入。对话仅提取可归属用户的陈述。每条线索保留依据、事实／倾向／推测、适用时间、来源及确认状态。只确认“保存所选线索”时，AI 推测仍保留来源和待核对状态。显式确认修改后的表述，仍需单独授权用于匹配。

在「我期待的连接」中，独立成行的「时间未知」保留为 `intent=none`。同一段原话紧接的日期或时效说明会保留在对应意愿的证据中。若时间说明后另有明确请求或排除，按实际表述记录其方向。报告中的相对时间需由本人核对后才能给发现接口指定匹配窗口。

## 本人导入外部个人画像

在同一 `POST /reports/preview` 请求中指定 `input_kind="external_profile"`、`source_medium="text"` 或 `"screenshot"`。传入本人检查过的文字、当前版本和这次读取许可；截图先识字并检查，再以文字进入该流程。可附材料标签与文件名。外部材料的解析、草稿评论均使用 `use_model=false`。保留现有报告入口的默认参数。

这一路径按句生成待核对摘录。外部画像的生成日期、资料覆盖范围和适用时间可能未知，导入时间单独写在报告上。`external_quote` 保留本人提交的原句和截图换行，`evidence` 记录当前表述的依据。私有字段 `external_speaker` 按显式标记区分作者或用户（`author`）、模型（`model`）、引用他人（`quoted`）和未注明（`unknown`）。`external_marker` 保留原标记，如「作者反驳：」。旧条目缺少角色时，界面显示「说话人未注明」。来源名、文件名和材料种类可通过该条的 `report_id` 找回。

他人引文仅作核对参考，直接选入保存时整次请求返回 422，保留草稿。本人可以先逐句改写为自己的表述，再明确勾选保存。改写后的条目仍保留原说话人、标记和摘录。整行「已关注」「分享」「收藏」「复制链接」等控件会被过滤，只有控件的输入返回 422。

客户端初始不勾选条目。本人可用现有草稿反馈接口按句提交「改为……」、删除、整体补充，或放弃整份草稿。`POST /commit` 中显式选中的条目成为本人认可的自我描述，`confirmed=true`。外部原句保留 `kind="inference"`，原句和修正的措辞可以回看；未选条目不进入正式版本或历史。贴文中的意愿或授权措辞不产生 Social Intent，也不授予匹配和披露。之后如单独选择用于发现，授权宿主只投影已核对的条目文字；文件名、私人原句与弃选文字不进入投影。

复验命令为 `python -m unittest -v personal_agent.test_agent`，测试覆盖外部文本、截图软换行、部分选择、草稿修正、旧授权隔离与逐句授权后的投影。第一次核对时，文章内容是否真实、是否仍适用，由本人决定。

保存后仍可使用本地反馈修正整份画像。对普通报告开启逐句模型修正时，服务会先从模型上下文移除全部外部画像条目。点选外部条目或对含外部条目的整份画像修改时，请传 `use_model=false`；传入 `true` 会在调用模型前返回 422。

## 关系发现接入

逐条匿名摘要的批准、撤销、修订号及同库事务示例见[发现与披露接入](DISCOVERY_INTEGRATION.md)。

- `GET /discovery` 返回经过确认、授权的陈述与 Social Intent，保留时间和证据类型。原始会话、来源笔记、私有评论及历史正文均留在个人侧。
- `GET /discovery/context-view` 和 Python 的 `Store.engine_context(owner)` 直接返回发现模块现有的 `ContextView`。已核对的 `binding` 提供共享主题键、线索角色，或邀请的场景、渠道和日期窗口。缺少必需参数的条目暂不进入此视图。没有足够证据确定时间、渠道时应保留空缺。
- 明确排除映射到 `Policy`。尚不能完整表达的硬限制使该用户的引擎快照暂停。对圈子或话题的柔性偏好保留在 Social Intent。修改事实后重新核对匹配授权。
- 缺省的对外预览为空。可信宿主可覆盖 `get_approved_previews`，或向 `Store.engine_context(owner, approved_previews=...)` 提供按条目 ID 索引的、在调用时有效的独立披露摘要。调用方必须检查授权的对象、用途和当前状态。
- `GET /discovery/changes?after=N` 对应 `Store.changes_since(owner, N)`，按版本返回受影响的条目 ID 和重新评估标记。消费者按用户重读最新快照，检查受影响的既有机会；新的排除条件也可能影响从未包含该条目 ID 的机会。处理成功后持久化游标。个人 Agent 不维护机会表。

## 验证与交接

```powershell
personal_agent/.venv/Scripts/python.exe -m unittest -v personal_agent.test_agent qa.test_report_contract qa.test_product.ReportTests
```

测试覆盖两种输入、报告元数据、证据归属、保存前后修正、歧义澄清、五类反馈、越权草稿访问、版本竞争、删除清理和发现服务的输入校验。使用临时数据库及虚构材料。

本次 Agent、报告契约及报告导入回归共 22 项通过。390 像素宽 Chromium 实测通过文件预览、保存前修正、保存后逐句评论、刷新回读及版本查看。模型测试使用替身响应，当前进程缺少真实模型配置。

跨模块验收可执行 `python -m unittest -v qa.test_product.JourneyTests`。报告修正产生机会、新增排除阻止新卡与撤回旧卡、独立摘要授权及撤销等宿主场景以[QA 记录](../qa/README.md)为准。

`api.py` 提供 FastAPI 路由，`reports.py` 处理报告元数据和草稿修正，`context.py / model.py / feedback.py` 处理文本与语义，`storage.py` 保存版本，`projection.py` 适配发现服务，`web/` 提供独立核对页。通用本地解析采用保守规则，含义复杂的反馈可能需要用户改写或选择模型。移动端真机、真实模型服务商和下游机会任务应分别联调。

