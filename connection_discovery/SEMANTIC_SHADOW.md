# 本地中文向量召回：顾桥与程也的双向回放

**在两组有干扰者的实验中，顾桥与程也都进入了彼此的 BGE Top‑2。** 保留原来的两个词键时，精确召回两次均没有找到对方。同样的授权文字交给字符二元组 TF-IDF 后，两组、两个方向都把对方排在第一。就这批样本而言，放宽精确键检索有价值；尚未观察到预训练模型相对于简单字面检索的排名优势。

## 独立 QA 组

固定评估日为 2026-12-09。独立 QA 提供十份虚构快照，按既有 `online` 邀约条件过滤后，八人有资格进入编码。林禾和容夏使用 `remote`，本协议不合并这两个渠道。每次查找都面对四名互补角色的人，其中三名是干扰者。两个方向单独计分；这组只有一对预设目标。

| 触发人 | 精确键 | BGE 目标排名及余弦 | BGE 前两名 | 同文本 TF-IDF 目标排名及余弦 |
| --- | --- | --- | --- | --- |
| 顾桥寻找愿意答疑的人 | 无命中 | 2 / 4，0.598058 | su-he 0.641441、程也 0.598058 | 1 / 4，0.056434 |
| 程也寻找此次答疑能帮到的人 | 无命中 | 1 / 4，0.575113 | 顾桥 0.575113、an-ke 0.567834 | 1 / 4，0.056434 |

su-he 获准使用的线索是辨认街景门牌和招牌，解决的是“在哪里拍的”。它与顾桥的街景原句高度相关，但没有提供可撤回的修复步骤。su-he 和 luo-yi 各有一条与目标更相似、却没有匹配许可的事实。编码输入捕获测试确认，两条都未进入查询或文档向量；两人各自获准的另一条事实正常参与竞争。[QA 输入与说明](../qa/SEMANTIC_RECALL.md) · [完整独立 QA 排名](examples/semantic_recall/qa-results.json)

## 第一组实验

第一组使用顾桥、程也和十名额外虚构控制人物。控制人物的事实和邀约已明确确认并允许本地匹配，均无对外预览授权。每个方向有六名实际竞争者。六对预期关系在运行模型前写入独立答案文件，排名完成后才读取答案。以下仅描述这些人工编写的任务。

| 触发人 | 原词键 | BGE 目标排名及余弦 | 排在目标前面的干扰者 | 同文本 TF-IDF 目标排名及余弦 |
| --- | --- | --- | --- | --- |
| 顾桥 | 无命中 | 2 / 6，0.598058 | mo-zi 提供音频剪辑版本回退，0.605714 | 1 / 6，0.072297 |
| 程也 | 无命中 | 2 / 6，0.575113 | wen-qi 需要批量扫描票据并检查缺页，0.592919 | 1 / 6，0.072297 |

在这六对的 12 次定向查找中，原词键命中 0 次；BGE 首位命中 10 次、前两位命中 12 次，平均倒数排名 0.916667。字面基线首位命中 11 次、前两位命中 12 次。两次定向查找共用同一对人物，不能作为两份独立用户反馈。余弦数值只宜在同一检索器内解释。[控制人物](examples/semantic_recall/controls.json) · [预期关系](examples/semantic_recall/expected.json) · [第一组完整排名](examples/semantic_recall/results.json)

## 模型、输入、预算

- 模型为 BAAI/bge-small-zh-v1.5 的 Xenova ONNX 转换，固定修订 `75c43b069aac4d136ba6bc1122f995fedcfd2781`。用 `onnx/model_quantized.onnx`、同修订的 `tokenizer.json` 和 CPUExecutionProvider，单线程逐条推理。取 last_hidden_state 的首位 CLS，512 维，L2 归一化。脚本校验两个文件的 SHA‑256；权重约 24 MB，默认缓存在仓库外。[固定模型修订](https://huggingface.co/Xenova/bge-small-zh-v1.5/tree/75c43b069aac4d136ba6bc1122f995fedcfd2781)
- 给定一人，严格取一条合资格的事实原文、换行、覆盖其本人主题的咨询邀约原文。两个文本模型使用同一文本；BGE 的查询单独加通用中文检索前缀“为这个句子生成表示以用于检索相关文章：”。没有加入姓名、角色词、主题键、预览、对方信息或预期答案。字面基线按中文/字母数字连续段取相邻双字符，用本组获准文档计算平滑 IDF，对加权词频向量取余弦。
- 先检查所有者匹配开关、暂停、场景与主题排除，以及每条事实和邀约的 read、match、confirmed、日期。按互补角色检索，再执行双向屏蔽及跨侧主题限制。两组使用完全相同的渠道、时间、角色和预算条件。目标仍使用 `undo-image-repair` 与 `scan-edit-history`。两位目标的输入取自虚构的第二次逐条授权记录。其余六篇自然报告不加载。[原始复核记录](examples/report_corpus/review.json)
- 每人最多比较六名合资格候选，取前两位，同分按内部 ID 稳定排序，每条最多 256 个 token。每人各编码一次查询、一次文档。第一组为 24 次前向、72 次定向余弦；QA 组为 16 次前向、32 次定向余弦。保存全部预算内候选的排序，以便检查落在 Top‑2 外的反例。没有调阈值、微调模型或改写样例词键。
- 原词键对照使用已有结构化影子召回，并限于同一有资格竞争的集合。两种文本检索使用相同获准内容，结果 JSON 附输入文本集合摘要。两者的 Top‑2 都只供内部候选核对。把目标原快照交还正式 v1，仍为 `Skip / no_basis`，双方预览为空。没有向机会表或 UI 发布任何结果。

## 复现

在仓库根目录、已安装发现模块和 Personal Agent 依赖的 Python 环境中执行：

```powershell
python -m pip install -r connection_discovery/examples/semantic_recall/requirements.txt
python -m connection_discovery.semantic_shadow fetch
python -m connection_discovery.semantic_shadow run --case controls
python -m connection_discovery.semantic_shadow run --case qa
$env:OVERLAP_TEST_EMBEDDING_DIR = Join-Path $env:LOCALAPPDATA 'Overlap-models/bge-small-zh-v1.5/75c43b069aac4d136ba6bc1122f995fedcfd2781'
python -m unittest -v connection_discovery.tests.test_semantic_shadow qa.test_semantic_corpus
```

fetch 只请求两个固定的公开模型文件，不读取语料。run 从本地文件加载权重，执行本地匹配并输出 JSON，无需 API 密钥。可用 `--model-dir` 指定仓库外缓存。可选真实模型回归会封锁 Python socket 连接并核对排名和分数；其他测试捕获实际编码输入，检查同一用户逐条权限和屏蔽。本实验不打开本机私有参考报告，不保存文本向量。它也没有测量大规模 ANN 检索性能、用户接受率或机会实际价值。[实验实现](semantic_shadow.py) · [测试](tests/test_semantic_shadow.py)
