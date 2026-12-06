# 手机浏览器参与者内测

同一参与者宿主提供 `/pilot/` 手机页面。每人输入自己单独领取的凭证。手机与 API 使用同一来源，凭证只在当前页内存中保存。刷新或关闭页面后，用本人凭证再次进入。设备之间不共享凭证。

## 首次体验

1. 进入账户后点「导入我的材料」，可粘贴一段关于自己的描述、选择文本文件或从系统选择器上传静态 PNG、JPEG、WebP。完整五段报告另有材料类型。先在手机上检查图片，点击同意后才上传至服务做离线文字识别。可以修改摘录、删去名字，也可以取消。
2. 点击「同意读取以上文字，逐句核对」。所有句子初始都未勾选。逐句查看来源、提出改写，再保存选中的句子。重新登录可读回。保存后的默认状态为私有。
3. 若明确希望用某句话找活动同伴，展开已保存的句子，选择与它相符的活动并授权。此页提供阅读、散步和语言交流三种人工选择。其余角色和场景的结构化接口见[授权客户端契约](../mobile/CONSENT.md)。服务给出的匿名措辞需要再核对一次，确认后才能向对方展示。
4. 也可以展开「单独填写本周活动意愿」。分别确认原本的活动、未来七天愿意结伴的活动，以及收到推荐的人可看见的原句。邮箱是可选项，只能在双方同意以后展示。每项保存和使用的目的均在按钮上标明，每项可独立撤回。这条活动试点使用现有 manual 路径，独立于报告条目的匹配路径。对于这条路径，三项都齐备后，规则才有机会生成一张卡。到期后可撤回旧意愿再填写新一周的选择。
5. 组织者在同一数据库运行 `discover`，参与者点击「刷新机会」，可接受、暂缓、拒绝或撤回。没有可发的机会时页面为空。每张机会还可以选填「愿不愿意收到」及「新增多少负担」，独立于实际介绍决定。本人可更新或撤回反馈。

## 参与者 HTTPS 入口

准备每人一份私有凭证。仓库根目录使用已装依赖的 Python，按需安装[截图 OCR](../personal_agent/SCREENSHOT_OCR.md)。先建好数据库所在目录。

```powershell
$py = (Resolve-Path 'personal_agent/.venv/Scripts/python.exe').Path
$db = Join-Path $env:LOCALAPPDATA 'Overlap/pilot/participants.sqlite3'
New-Item -ItemType Directory -Force -Path (Split-Path $db) | Out-Null
& $py -m privacy_consent --db $db create-user
& $py -m privacy_consent --db $db serve --port 8418
```

反向代理在已配置的 HTTPS 域名上将整个来源转到 `127.0.0.1:8418`，保持浏览器到宿主的身份验证。向参与者单独传递建号输出中的 `token` 值。也可以使用受参与者设备信任且与域名匹配的证书直接启动服务：

```powershell
& $py -m privacy_consent --db $db serve --host 0.0.0.0 --port 8443 --tls-cert $certPath --tls-key $keyPath
```

在 mobile 依赖已安装的环境中，生成只包含入口地址的共享二维码。把下方示例域名换成实际配置的 HTTPS 域名。

```powershell
node mobile/scripts/pilot-qr.cjs https://pilot.example.org/pilot/ pilot-qr.png
& $py -m privacy_consent --db $db discover
```

## 同 Wi-Fi 的虚构账号彩排

选择独立测试库并为 A、B 分别运行一次 `create-user`。指定现场 WLAN 接口的局域网地址。

```powershell
$testDb = Join-Path $env:LOCALAPPDATA 'Overlap/pilot/rehearsal.sqlite3'
& $py -m privacy_consent --db $testDb create-user
& $py -m privacy_consent --db $testDb create-user
& $py -m privacy_consent --db $testDb serve --host <现场电脑的局域网IP> --port 8417 --fictional-lan
```

同一 Wi-Fi 上扫码打开 `http://<现场电脑的局域网IP>:8417/pilot/`。这个 HTTP 彩排入口要求确认只用虚构材料和本场测试凭证。IP 随现场网络变化，重新生成二维码即可。手机需要能从 Wi-Fi 访问电脑上的监听端口。

## 复验与交接

```powershell
& $py -B -m unittest -q privacy_consent.test_pilot privacy_consent.test_participant_feedback
& $py -m pip install playwright
& $py -m playwright install webkit
& $py -B -m qa.pilot_browser
```

浏览器复验从空账户、独立临时库和 390 × 844 的 WebKit 视口开始。真实 OCR 处理自制 PNG 后，脚本实际编辑转写、选择一条、修改并保存。两个账号各自确认散步意愿及具体披露措辞，正式发现后分别答复，核对双方同意前后的邮箱可见性、独立反馈与撤回，退出重登读回本人画像。此环境通过了整条浏览器路径。实体 iPhone 的系统相册、相机扫码和 Safari 手感仍需在手机上核对。

静态资源在 [pilot_web](pilot_web/)，使用现有个人 Agent、匿名措辞审批、决定和反馈端点。手动意愿通过 `GET /me/pilot-fields` 读取本人已授权的当前值。 `PUT /me/pilot-fields/{field}` 同时要求 `value`、`allow_read=true`、`allow_use=true`，在同一事务内复用宿主已有读取、匹配或披露许可。 `DELETE` 撤回该字段并清除值。服务不以参与者的身份运行全局发现。
