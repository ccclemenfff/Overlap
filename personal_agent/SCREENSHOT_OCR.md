# 外部个人画像的截图识别

手机先在本机展示选中的静态 PNG、JPEG 或 WebP。用户允许本次读取后，客户端把图片发给自己的 Personal Agent 服务。服务在自己的 CPU 上用 RapidOCR 识别，直接返回可供本人校对的文字。识别阶段只使用内存，模型随可选安装包提供。本人可校正错字和说话人标记，删除状态栏或水印后再提交草稿。

## 安装与验证

在运行 Personal Agent 或参与者宿主的同一个 Python 环境，从仓库根目录运行：

```powershell
python -m pip install -r personal_agent/requirements-ocr.txt
python -B -m unittest -v personal_agent.test_screenshot_ocr
```

测试在内存绘制带简体中文及英文的虚构样本，分别编码为 PNG、JPEG 和 WebP，经过同一 HTTP 接口识别。用例会核对两行文字并禁用 Python socket 的外连。可通过 `OVERLAP_OCR_TEST_FONT` 指定简体中文字体。检查 unittest 的跳过计数以确认本机具备相应依赖、字体与 WebP 编解码支持。

Windows 本机回环 HTTP 已用临时参与者账号和新绘制的静态 WebP 验证识别、文字编辑、预览、保存及读回。识别后画像仍为第 0 版，勾选保存后为第 1 版，文件名和校对后的摘录可读回，匹配权限保持关闭。

## 调用

使用当前参与者的 Bearer 令牌调用 `POST /api/personal-agent/reports/screenshot-text?read_allowed=true`，请求体为原始图片字节，`Content-Type` 为 `image/png`、`image/jpeg` 或 `image/webp`。成功结果为 `{"text":"识别的各行文字"}`。宿主对该响应设置 `Cache-Control: no-store`。浏览器或 App 可将返回值放进可编辑输入框。用户完成校对后，复用 `/reports/preview`，指定 `input_kind=external_profile`、`source_medium=screenshot` 并提交检查过的文字。

每张图片最多 8 MiB、1,600 万像素，长边最多 8,192 像素。仅接收单帧静态图。缺少读取许可返回 403，动画或实际编码与 MIME 不符返回 415，图片或文字超限返回 413。破损图和未识别到文字时返回 422。服务暂时忙时返回 429，宿主缺少 OCR 依赖时返回 503。Pillow 缺少 WebP 解码支持时，WebP 请求返回 503，可转换成 PNG、JPEG 或直接粘贴文字。

当前实测覆盖普通清晰的横排简体中文和英语。压缩、混排行列、艺术字和过长截图的识别效果需由本人核对。这个接口不写入画像、授权、草稿或识别结果缓存。
