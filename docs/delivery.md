# 契衡交付验收报告

第六批以集成提交 `05c0e31` 为本轮 T20 起点。运行环境为 Windows、Intel Core i7-13650HX、RTX 4060 Laptop（8 GB）、Python 3.11.18、Node.js 24.15.0、pnpm 11.25.0 及本机 Edge。在线模型推理和知识检索计时均使用 CPU，原锁离线模型复算配置为两线程。运行库、样本和新评测产物均写入隔离目录。本机装置未发起真实 DeepSeek 调用，本轮费用为 0 元。

## 业务路径与验证命令

- 首页的 3 类仿真示例沿用 V2 正文，生成 UTF-8 TXT 并走实际上传、确认、审查、归档和报告路径。文件名和正文带「仿真示例」。离线定稿预览依旧可用。修复前 Edge 回归在点击示例后等不到上传响应，修复后 3 类示例均生成独立的服务端任务并预览报告。
- [交付用例](../tests/desktop_delivery.py)另生成可解析、可打开的 PDF、DOCX、TXT 各一份。公开材料直接读取[项目已归档的三份市场监管部门合同示范文本](../knowledge_sources/contracts)，核对正文 SHA-256，从冻结的条款行号提取工业品买卖、消费服务、房屋租赁原文节选，仅重排为不同文件格式。确认页填写演示主体，未使用私人签署合同。业务风险评估另用 3 份仿真材料，各含 6 条合同约定，二者输出单独记录。用例走真实解析、原件字节比对、模型推理、规则核对、独立审查、报告和 A4 PDF；另覆盖取消和公开租赁节选脱敏失败时的本地保留；`desktop_agents.py` 单独验证无密钥降级。报告全页分页和采纳内容由 [A4 报告用例](../tests/desktop_report.py)验证。归档隔离、重启持久化、风险处置与故障重试分别由下表用例验证。
- 文档异常包含空文件、不支持格式、没有文本层、加密、解析失败；浏览器错误反馈与重选见 `desktop_import.py`，格式错误和资源限制见 `test_documents.py`、`test_parsed_documents.py`。SQLite 空库建库和旧库从 `0004_review_workflow` 升到 `0010_contract_qa` 后重复升级通过，旧原件哈希、审查立场和任务状态一致，完整性和外键检查通过。日志为 `storage/tests/06/migration-85095940/migration.log`。
- 依 [README](../README.md)执行 pytest、前端类型检查、构建和 Edge。`frontend/preview.py` 在 1280×720、1366×768、1920×1080 检查正式构建的 12 个视图，并在知识库和竞技场验证本机服务离线反馈。同一脚本在三档尺寸打开 `baseline-v2` 冻结快照，单独核对关键词 1 条／向量 3 条和竞技场差异筛选，截图由 `frontend/dist/frozen-*.png` 输出。连接本机服务后，`desktop_library.py`、`desktop_lab.py` 分别验证实际知识检索和竞技场交互，其他 Edge 回归验证真实进度、阅读器、档案及 A4 报告。
- 生产构建将首页动画改为 Motion 的 `domAnimation` 功能集，原动画与交互保留。相同 Vite 配置下生产 JS 从 1,255.73 kB 减至 1,209.06 kB（−3.72%），gzip 从 420.86 kB 减至 407.49 kB（−3.18%），CSS 为 46.89 kB（gzip 11.24 kB）。构建仍报告单块超过 500 kB，保留单脚本构建以供 V2 单文件预览。这里记录构建体积，未测量浏览器冷缓存载入时延。

整条 Edge 交付回归通过。启动脚本返回 HTTP 200 并在隔离目录建立 SQLite 库。工作树日志在 `storage/tests/06/issue-21/`，其中 `delivery.log`、`launcher.log`、`typecheck.log`、`build.log` 和 `preview.log` 分别记录主链路、启动、类型、构建及 V2 对照。`desktop-delivery-k3tuudqg/public-excerpts.json` 记录三份公开节选的来源、文件摘要和节点状态。PDF、DOCX、TXT 的上传至阅读器分别为 48.480、45.411、45.233 秒，抽取节点分别为 37.656、35.047、36.110 秒。

## 关键条款与实体实测

独立测试共 72 份仿真合同，买卖、服务、租赁各 24 份，以模板家族隔离，使用源材料和程序标注。真实人工和独立模型复核均为 0%。以段落跨度和类别严格匹配条款，微平均召回 **408 / 528 = 77.27%**，通过 65% 验收底线，未达 80% 努力目标。总体精确率 73.78%，F1 75.49%。各类别分母与逐类精确率、召回率和 F1 见锁定测试报告。

| 类型 | 命中 / 金标 | 条款精确率 | 条款召回率 | 条款 F1 |
| --- | ---: | ---: | ---: | ---: |
| 买卖 | 168 / 192 | 87.96% | 87.50% | 87.73% |
| 服务 | 96 / 168 | 78.69% | 57.14% | 66.21% |
| 租赁 | 144 / 168 | 60.00% | 85.71% | 70.59% |

服务合同召回低于总体验收底线，租赁合同误报较多。实体按起止位置与类别严格匹配，四组使用相同金标段落输入，计时按单合同、一次预热，含推理与位置转换。下表的分类型列为 F1，总体及分类报告均在本轮复算中与历史数值一致。实测选中 MacBERT + Softmax。

| 方法 | 精确率 | 召回率 | Micro-F1 | 买卖 / 服务 / 租赁 F1 | 平均 / P95（ms） |
| --- | ---: | ---: | ---: | --- | ---: |
| 规则基线 | 100.00% | 50.00% | 66.67% | 66.67% / 66.67% / 66.67% | 0.103 / 0.159 |
| BiLSTM-CRF | 86.11% | 75.35% | 80.37% | 93.33% / 92.78% / 55.00% | 29.46 / 34.48 |
| MacBERT + Softmax | 95.64% | 87.50% | 91.39% | 93.33% / 93.33% / 87.73% | 649.48 / 745.83 |
| MacBERT + CRF | 95.24% | 83.33% | 88.89% | 80.00% / 93.33% / 93.33% | 675.46 / 751.36 |

条款识别平均 650.64 ms、P95 738.72 ms。以上为本轮隔离 CPU 复算，排除加载与汇总时间。第三批锁定训练的种子为 `20261214`，同一 RTX 4060 Laptop。BiLSTM-CRF 15 轮合计 16.41 s、峰值已分配显存 98.65 MiB；MacBERT + Softmax 6 轮合计 60.43 s、1,889.65 MiB；MacBERT + CRF 6 轮合计 100.65 s、1,889.66 MiB。本轮沿用并校验权重。

### 复现原锁

先依[数据及标注](contract-corpus.md)、[训练命令](bilstm-experiment.md)和[模型选型与评测](nlp-evaluation.md)准备环境。锁 `508b4a54f834900772ab43b43d91bff045a1d31d3815867453b2f8d383c86ce6` 按评测源码文件集合校验。用 `522f117d6971090ccbae9697f7b22fd5bdf068f9` 的 `contract_nlp` 和 `contract_corpus` 源码，在隔离目录运行。新机器需从原验收环境另行取得产物。将原 `storage` 的锁定权重、分词器、编码器、训练记录、验证报告、选型记录、条款分类器和锁复制到隔离产物根，保留原目录布局；隔离运行目录中不能已有 `test.json`。也可按训练文档开展新的离线实验；新权重属于新运行，正式服务仍使用已验收的原锁。从该版本源码目录执行以下命令，`$dataset` 指向锁对应的正式语料（本机为 `storage/tests/03/recovered/zh-contracts-v2`）。

```powershell
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
python -m contract_nlp.evaluation evaluate --dataset $dataset --storage $isolatedStorage --run-id batch03-recovery-01 --lock-sha256 508b4a54f834900772ab43b43d91bff045a1d31d3815867453b2f8d383c86ce6
```

本轮 `storage/tests/06/model-recheck-64674807/experiments/batch03-recovery-01/test.json` 的 SHA-256 为 `4a1d9bc9a0ae490a21bcb52d4a452288804e7539150f79de00f39ef592f51c6c`。其严格匹配分数与历史测试一致，耗时独立记录。

## 本地风险实测

[仿真风险金标](../tests/delivery_cases.json)由开发助手在运行风险输出前冻结于 `2339203`。共 3 份仿真合同，每类 1 份，每份 6 条约定，共 8 个金标风险，真实人工与独立模型复核均为 0%。通过正式本机工作流跑锁定模型、规则和融合，按合同内风险类别、涉及方与证据所在条款匹配；缺失类核对类别、涉及方和缺失条款类别。每条金标最多配对一次。关闭增强，仅度量本地路径。

| 合同类型 | 正确预测 | 多报 | 漏报 | 上传至阅读器（秒） | 抽取节点（秒） |
| --- | ---: | ---: | ---: | ---: | ---: |
| 买卖 | 0 | 0 | 2 | 51.346 | 39.485 |
| 服务 | 3 | 0 | 1 | 50.646 | 39.625 |
| 租赁 | 1 | 0 | 1 | 49.834 | 40.547 |
| 合计 | 4 | 0 | 4 | | |

总体精确率 100.00%，召回率 50.00%，Micro-F1 **66.67%**，未达到 75% 努力目标。漏检为买卖合同中未确认交货地点和较长回款周期、服务合同的缺失争议条款、租赁合同中表述间接的维修责任。结果仅代表当前小样本，零误报只反映这 3 份材料。未用此评估调参。由 Edge 计时的上传至阅读器耗时包含上传、解析、可取消子进程的启动、模型加载和审查流程；抽取节点耗时也包含进程和模型准备，计时口径与上述权重已预热的独立推理不同。

运行记录为 `storage/tests/06/issue-21/desktop-delivery-k3tuudqg/risk-evaluation.json`，包含文档哈希、按类误差和各节点耗时。按 [README](../README.md)运行 `desktop_delivery.py` 可在新隔离目录复算。

## 检索与云端边界

`zh-contract-knowledge-v1` 的 111 条知识包含法规 70 条、示范条款 16 条、业务规则 25 条。通过 `contract_knowledge verify` 复核原正式产物，再用 [39 条固定查询和现有索引](knowledge-base.md)复算，逐查询与汇总排序同第五批。下表为 Recall@5 和 MRR。

| 检索方案 | Recall@5 | MRR |
| --- | ---: | ---: |
| BM25 | 98.72% | 96.15% |
| BGE + FAISS | 96.58% | 95.73% |
| RRF 混合 | 98.72% | 97.44% |

复算文件 `storage/tests/06/model-recheck-64674807/knowledge-evaluation.json` SHA-256 为 `84307fbda8ff0cadc2c84e2da3489f49981e910a5df362a3f91f6b4284c7ed0b`，BGE 路径约 29.35 s（含模型加载），混合路径约 0.42 s（复用缓存）。固定查询来自小型策展知识库，标注由开发助手冻结，未做多人复核。

真实本地流程验证无密钥时保留规则结果。付费请求、模型生成、引用校验、预算并发和超时以可控测试替身验证。真实 DeepSeek 的质量、时延与计价没有本轮实测数据。核验过程依合同锚点、版本化知识和固定适用条件检查；云端增强受脱敏词汇、片段及 token 限制，云端问答自由文本统一标为待复核，可定位引用用于人工回查。系统输出用于定位待核对事项，签约判断仍由审查人作出。

## 回滚

从当前版本回滚前停止本机服务，将 `storage/runtime` 整体复制到单独目录，保持原件数据库及设置在同一备份内。返回第 5 批 `checkpoint-05` 时在独立工作树按其锁文件构建，并对备份副本启动检查。第 6 批沿用 `0010_contract_qa`，报告从已有审查快照读取，无新增迁移。第六批之前的存档仍可读取；回滚 UI 后可用第五批功能继续打开原有任务。保留 `storage/models`、`storage/experiments`、`storage/knowledge` 和 `storage/indexes` 的原版本，恢复前排除运行中写入。

## 规格覆盖

下表编号对应 [Spec #1 的用户故事](spec.md)。Python 和 Edge 文件均位于 `tests/`，可用文件名定位。涉及生成式模型的路径分别列明本机、降级及替代边界。

| 编号 | 验收行为 | 行为证据 |
| ---: | --- | --- |
| 1 | 选择或拖放 PDF、DOCX、TXT | `desktop_delivery.py`、`desktop_parsing.py`、`desktop_import.py` |
| 2 | 一键体验买卖、服务、租赁 | `desktop_delivery.py`，真实持久化和报告 |
| 3 | 无效文件显示原因并可重选 | `desktop_import.py`、`test_documents.py`、`test_parsed_documents.py` |
| 4 | 修正合同类型及主体，原文保留 | `desktop_import.py`、`desktop_delivery.py` |
| 5 | 选择立场及业务角色 | `test_review_rules.py`、`desktop_archive.py` |
| 6 | 其他合同通用抽取及覆盖说明 | `test_review_extraction.py`、`test_review_rules.py` |
| 7 | 云端开关、脱敏与关闭时零外发 | `desktop_settings.py`、`test_cloud.py`，出站模拟 |
| 8 | 进度、耗时、输出摘要 | `test_workflow.py`、`desktop_import.py`、`desktop_delivery.py` |
| 9 | 取消、重试、本地结果 | `desktop_delivery.py`、`test_workflow.py`、`desktop_agents.py` |
| 10 | 三栏、查找、缩放与原件 | `frontend/preview.py`、`desktop_parsing.py` |
| 11 | 目录、关键条款、要素、风险与原文联动 | `desktop_extraction.py`、`desktop_risks.py`、`desktop_parsing.py` |
| 12 | 七类要素分类 | `test_review_extraction.py`、`desktop_extraction.py` |
| 13 | 同段多标签并保留金额 | `test_review_extraction.py`、`test_clause_semantic.py` |
| 14 | 数值、缺失、语义和跨条款冲突 | `test_review_rules.py`、`test_review_agents.py`；云生成模拟 |
| 15 | 等级、主体、触发、证据、来源 | `test_review_risks.py`、`desktop_risks.py` |
| 16 | 缺失范围与相关章节 | `test_review_rules.py`、`desktop_risks.py` |
| 17 | 等级、状态、原文顺序 | `desktop_risks.py`、`frontend/preview.py` |
| 18 | 评分权重及去重 | `test_review_risks.py`、`desktop_risks.py` |
| 19 | 侧边抽屉修订差异 | `desktop_revisions.py`；草案生成模拟 |
| 20 | 忽略、恢复、采纳和原件保留 | `desktop_revisions.py`、`test_review_risks.py` |
| 21 | 当前合同问答和引用定位 | `desktop_qa.py`、`test_contract_qa.py`；本地及云生成模拟 |
| 22 | 证据不足提示 | `test_agent_evidence.py`、`test_contract_qa_cloud.py` |
| 23 | 分类、类型筛选、三种检索、来源 | `desktop_library.py`、`test_knowledge_api.py`，正式索引复算 |
| 24 | 分页、缩放、打印 A4 与采纳 | `desktop_report.py`、`desktop_delivery.py` |
| 25 | 档案筛选、三种排序 | `desktop_archive.py`、`test_archive.py` |
| 26 | 重启后还原 | `desktop_archive.py`、`test_workflow.py`、`desktop_qa.py` |
| 27 | 重审隔离 | `desktop_archive.py`、`test_archive.py` |
| 28 | 确认删除及关联数据隔离 | `desktop_archive.py`、`test_archive.py` |
| 29 | 硬件、模型、云端连接与存储 | `desktop_settings.py`、`test_system_status.py`，云连接模拟 |
| 30 | 数据来源、划分及 BIO 样本 | `desktop_lab.py`、`test_lab.py` |
| 31 | 同文四组抽取及差异 | `desktop_lab.py`、`test_lab.py`，锁定模型 |
| 32 | 真实训练曲线、指标、资源和时延 | `desktop_lab.py`、本报告的原锁复算 |
| 33 | 数据、训练和评测复现 | [README](../README.md)、[数据](contract-corpus.md)、[训练](bilstm-experiment.md)、[评测](nlp-evaluation.md) |
