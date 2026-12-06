# 人工复核的 AI 机会试点

这个入口可在真实宿主写入参与者机会表，使用与原正式卡相同的双向同意、反馈、到期和撤回流程。组织者显式选择试点。本期支持有不同主题词的讨论与共同活动，每人已确认一条事实、一条同场景邀约，并分别批准对应的匿名预览。没有合适的已审定措辞，候选就不能进入本试点。普通 `discover` 仍运行现有规则。

## 从候选到正式卡

以下命令在仓库根目录运行。先准备有已授权记录的参与者宿主 `$db`、[固定 BGE 权重和本地依赖](../connection_discovery/SEMANTIC_SHADOW.md)及一个已配置的本机推理服务（OpenAI 兼容 Chat Completions 的 JSON 对象模式）。推理服务应在本机直接运行，不配置转发到云端。试点只接收回环 IP。不要让参与者提交处理端点。

1. 用一个变化的账户触发后台检索。索引从同一数据库事务中取得当前报告授权视图；每次触发默认扫描最多 24 行，评估前保留最多 2 人。输出仅供组织者，用 UTF-8 保存到受控目录。

   ```powershell
   $py = (Resolve-Path personal_agent/.venv/Scripts/python.exe).Path
   & $py -m privacy_consent --db $db shortlist-reviewed --trigger $trigger --model-dir $modelDir | Out-File -Encoding utf8NoBOM $ranked
   & $py -m privacy_consent --db $db prepare-reviewed $ranked --case-id $caseId --endpoint http://127.0.0.1:8042/v1 --model $localModel
   ```

2. 将返回的 `review_id` 分别提供给相关账户。每人用自己的 Bearer 令牌读取 **GET `/me/model-reviews/{review_id}`**，核对本人将交给模型和内部审核员的两段原文、模型、端点、日期和用途。响应只包含本人范围。只有本人明确同意才 **PUT** 同一路径，提交 `{"scope":"<刚读到的范围指纹>"}`。参与者可用 **DELETE** 同一路径取消，已经发布的卡也会关闭。这个授权入口当前由 API 提供，现有手机页面尚未接入。
3. 组织者发起判断。数据库事务先核对双方范围，原子领取一次请求，再在事务外调用模型。双侧当日授权、匹配资格、逐项预览授权和证据版本均有效才能发送。运行期间撤权会阻止采用返回值。服务异常或进程中断会用尽本次请求，重复执行不会再次发送。已发出的请求无法撤回。

   ```powershell
   & $py -m privacy_consent --db $db judge-reviewed $reviewId
   ```

4. 审核员在私有终端逐人检查输出中 `judgment` 和 `scope`。核对谁发起、谁接收、做几次，两人的收益、负担和时间是否各有原句支撑。把“愿意提供材料”解释成“愿意替别人校对”时应放弃发布。再核对双方各自批准的匿名摘要能否让参与者理解这件事。只有 `status=propose` 才有收据。宿主只存处理元数据与结果指纹，运营者不向参与者转发内部结果。确认后执行：

   ```powershell
   & $py -m privacy_consent --db $db publish-reviewed $reviewId --reviewed-receipt $receipt
   ```

5. 两名参与者各自从 `GET /me/opportunities` 看到 Pending 卡。对方的描述仅使用本人单独批准的匿名摘要。卡片还会展示自己的邀约及双方窗口重叠的说明。默认前端可沿用 `explanation.action`；API 客户端可读取 `explanation.own_invitation` 帮助本人回顾意愿。接受、暂缓、拒绝、撤回和反馈沿用现有接口。双方分别接受后才可能看到已授权的联系方式。

提名文件只用于定位候选；许可、预览措辞与引用始终由宿主从当前授权表重新取得。发布前、每次读卡、每次决定时均重核。改变事实或邀约、撤销截图报告或撤销预览，旧卡会关闭。相同证据反向触发或重试不会重复发卡。片段、画像或策略的版本变化后需要重新检索。该版本按整个账户快照保守失效，尚未细分无关条目的变更。

## 验收

```powershell
& personal_agent/.venv/Scripts/python.exe -B -m unittest -v privacy_consent.test_reviewed qa.test_reviewed_delivery
```

自动测试使用独立临时库、不同主题键和虚构报告。注入式判断回复检验授权、并发边界、引文校验、发布和撤回，不能估计实际模型的推荐质量。未配置单机推理端点时可以检索、准备授权和运行这些测试。此改动不会为已运行的内测数据库自动发布机会。真人价值仍要通过当事人的私下反馈验证。
