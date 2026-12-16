# 法律知识库与 RAG 混合检索

本文件记录 V2 知识库（Issue #4 / T03）的正式版本、可核验来源、构建与评测命令、实测检索指标、资源耗时、接口复用方式和已知限制。知识库本身只提供可回查的法规、示范条款和本地审查知识依据，不生成法律意见；合同审查与依据核验、条款修订、智能问答和系统设置由后续 Issue 在此检索接口上接入，分别见 [受控多智能体审查与依据核验](agents-workflow.md)、[按需条款修订智能体与修改建议](revision-agent.md)、[合同智能问答与引用定位](contract-qa.md) 与 [系统设置与运行状态](system-settings.md)。

## 知识与来源

正式版本为 `zh-contract-knowledge-v1`，共 111 条知识条目，分为三类：

| 分类 | 数量 | 来源快照 | 说明 |
| --- | ---: | --- | --- |
| 法律法规 `law` | 70 | `knowledge_sources/law/` | 《中华人民共和国民法典》合同编通则、买卖合同、租赁合同、技术咨询与技术服务合同选条 60 条；《保障中小企业款项支付条例》（国务院令第 802 号，2025 年 6 月 1 日施行）选条 10 条。 |
| 合同示范条款 `model_clause` | 16 | `knowledge_sources/contracts/` | 市场监管部门合同示范文本库公开的京津冀地区工业品买卖合同（BTHF-2023-0102）、医疗美容消费服务合同（市场监管总局 2023 版）、城镇房屋租赁合同（市场监管总局 2025 版）选段，从官方 HTML 快照逐行提取并校验正文摘要。 |
| 业务审查知识 `rule` | 25 | `docs/risk-rules.md`、`backend/rule_catalog.py`、`backend/rule_checks.py` | 本地 25 条规则编号、核对项、适用合同类型、风险等级与业务口径；阈值和等级是业务复核线，不是法定标准。 |

每条条目保存标题、版本、分类、适用合同类型、适用条件、条款锚点/规则编号、正文和来源信息：发布机构、标题、官方 URL（本地规则为 `null`）、快照相对路径、快照 SHA-256、获取日期与来源摘要。通用条目以 `contract_types: ["common"]` 保存，按合同类型过滤时适用于买卖、服务、租赁；`contract_type=common` 只筛选显式的通用条目。

来源获取日期：两部法规快照为 2026-12-16；三份市场监管部门公开示范文本 HTML 沿用第三批语料的官方源快照，于 2026-12-14 获取；本地规则文档与代码快照于 2026-12-16 固定（各来源日期见条目来源字段与 `sources.json`）。法规与示范文本均来自公开官方渠道，具体来源、URL、许可/使用条件见 [知识来源说明](../knowledge_sources/README.md) 和 [sources.json](../knowledge_sources/sources.json)。法律与示范文本快照原文不做改写；固定快照不随官方网站日后改版自动变化，更新法规或示范文本需要新建知识版本并重新评审。固定查询集和相关性标注位于 [queries.json](../knowledge_eval/queries.json)，在运行正式评测前已冻结。

### 正式产物与摘要

正式产物保存在主仓库 `storage/` 下，不提交 Git，不写入 `storage/runtime` 演示库，未创建 Alembic 迁移（采用文件版本化存储，无数据库 schema 变更）：

- 知识版本：`D:/contract-risk-analyzer/storage/knowledge/zh-contract-knowledge-v1/`
- 索引版本：`D:/contract-risk-analyzer/storage/indexes/zh-contract-knowledge-v1/`

正式构建于 UTC `2026-12-15T16:41:04+00:00`（北京时间 2026-12-16）完成。JSON 清单与主要文件：

| 文件（相对存储根） | 字节数 | SHA-256 |
| --- | ---: | --- |
| `knowledge/zh-contract-knowledge-v1/items.json` | 155263 | `1d8a9793f9e5aa9f17c69fb2108630a2ce60f731bbea6087ffefabf5e9674c93` |
| `knowledge/zh-contract-knowledge-v1/manifest.json` | 5887 | `f20e72a781dbf894e15b78722744fee9321626b4b14239330312f2efb0e637e0` |
| `knowledge/zh-contract-knowledge-v1/evaluation.json` | 59266 | `c64189fdead6fe24956a8560e6558d49cea12641f15c3fa4ec9cbef0ddd6549f` |
| `indexes/zh-contract-knowledge-v1/bm25.json` | 162750 | `814641ea747503ca7d7faf58a2ae9085b3957b14ea209bbec4970458e7eb5767` |
| `indexes/zh-contract-knowledge-v1/vectors.faiss` | 227373 | `65fa520bad86bbe1737dd22d46a51123739147c431439d4f79f157e41c12e68d` |
| `indexes/zh-contract-knowledge-v1/manifest.json` | 1718 | `d76c98534b092a688a68200bb483ed6c70058bef9a5ad62f98374f4bafc15f75` |

来源快照（同时复制在 `knowledge/zh-contract-knowledge-v1/sources/` 并由清单校验）：

| 来源快照 | SHA-256 |
| --- | --- |
| `sources/law/civil-code-2020.json` | `2d11efc5309f23fcf8dbf0b3d0fcce0a70e808b233c93b92a79266384ee8aaf4` |
| `sources/law/sme-payment-regulation-2025.json` | `61e474cff7ed5036487e693380d56b2878ab939dc0a14bad92ad51a814989fed` |
| `sources/contracts/sales.html` | `4ac631bb92b57bbd13a9f0563ea1fb5be57549b514f9955df1a2d3906465d3fe` |
| `sources/contracts/service.html` | `7608fa4491d226c37868f9787caa4e420be54ffc7da8c4bb0ab02b78924cb293` |
| `sources/contracts/lease.html` | `7bd563008a9846d3f941f0315f7f4476204aa14ff7a68cf5cce812902e01a3d5` |
| `sources/contracts/clauses.json` | `46a8efd035510077778cf6a6c6b90987756d0041326e0a62d016c5f8c35ceef5` |
| `sources/rules/risk-rules.md` | `b381e493678edbd72554e7b2608c67e7c004815b9066f15609c538340a2662cb` |
| `sources/rules/rule_catalog.py` | `cb06da2e812bf53a156bc79765dd397bf9799ed5256782a544a2b0785792c38f` |
| `sources/rules/rule_checks.py` | `fc1936af196f894c53eae5926a8a87ec38833de808a786bdd709a423763b40e5` |
| `sources/sources.json` | `1cc3ba81afbd2ba0e641ace38fd74dc3f8157a07f722125f058db96ed055eb65` |

原始官方文件的可核验摘要记录在快照内：民法典官方 DOCX SHA-256 为 `6926a597a66c5aad4803591ce9a51a8eebe847260f5ba2805210b608ded78353`（国家法律法规数据库，`bbbs=ff808081729d1efe01729d50b5c500bf`）；《保障中小企业款项支付条例》官方页面原始字节 SHA-256 为 `b091ff4ef4a9166d7d583eb1d551327d95a827716c2b818f6ca97062376c4a54`（中国政府网）。

向量模型固定为本地缓存中的 `BAAI/bge-small-zh-v1.5`，修订 `8399f11f8da998fe932df2684586c92024219d05`，文件摘要：

- `config.json`：`3853a7979202c348751b753e36f579c41d8da7d36af617d3d907e1fc9b441f2a`
- `model.safetensors`：`354763b9b1357bc9c44f62c6be2276321081ed2567773608c0d0785b61d5a026`
- `tokenizer.json`：`48cea5d44424912a6fd1ea647bf4fe50b55ab8b1e5879c3275f80e339e8fae26`

清单 `knowledge/<版本>/manifest.json` 记录每个文件与来源快照的 SHA-256、来源版本、条目数量与分类；`indexes/<版本>/manifest.json` 记录绑定的知识清单摘要、模型版本与文件摘要、BM25 参数、RRF 参数、FAISS 维度与索引参数、文件摘要和构建耗时。索引和模型权重均不进入代码仓库。

## 检索与融合方法

- 关键词检索：`jieba==0.42.1` 精确模式分词，NFKC 规范化、转小写并过滤纯标点；`rank-bm25==0.2.2` 的 `BM25Okapi`，参数 `k1=1.5, b=0.75`；只返回得分大于 0 的候选。
- 向量检索：固定本地 BGE 模型离线加载（`BertModel` + 快速分词器，`local_files_only=True`），取 `[CLS]` 末层向量（`last_hidden_state[:,0]`）并做 L2 归一化，最大长度 512，CPU 批大小 16，无查询指令前缀。`faiss-cpu==1.16.1` 的 `IndexFlatIP` 存储 512 维归一化向量，内积等价余弦相似度。
- 混合检索：BM25 排序与向量排序经 RRF 融合，`k=60`，融合得分 `Σ 1/(60+rank)`；同分按条目标识字典序稳定排序。返回结果带 `rank`、当前模式得分、`keyword_rank`、`vector_rank` 和 `matched_by`（`keyword`/`vector`）命中标记，页面据此显示“关键词/语义相关”标记并切换比较三种模式。
- 过滤：知识分类 `law`、`model_clause`、`rule` 与合同类型 `sale`、`service`、`lease`、`common` 在排序前过滤候选；`sale`/`service`/`lease` 同时包含 `common` 通用条目，`common` 只返回通用条目。查询、分类、合同类型、模式与返回上限由 Pydantic/FastAPI 边界校验，越界或非法值返回 422。
- 失败反馈：版本目录或索引缺失返回 503 `knowledge_index_missing`；文件摘要不符或 JSON 损坏返回 503 `knowledge_index_corrupt`；来源快照缺失或摘要不符返回 503 `knowledge_source_invalid`；向量模型缺失或摘要不符返回 503 `knowledge_model_invalid`；不存在的条目返回 404 `knowledge_item_missing`；检索无结果返回 200、空列表和“未找到相关资料，请调整关键词或筛选条件。本结果不虚构依据。”，不填充替代依据。API 每次请求都会按清单重新校验摘要，因此已缓存检索器后篡改来源或索引也会立即得到错误反馈；CLI 校验失败返回非零退出码。

## 复现命令

在仓库根目录使用 Python 3.11 的 `contract-risk` 环境和固定本地模型；所有构建、校验、评测均不访问网络。运行前设置离线与 CPU 环境变量：

```powershell
$storage = "D:/contract-risk-analyzer/storage"
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
$env:CUDA_VISIBLE_DEVICES = "-1"
python -m contract_knowledge build --version zh-contract-knowledge-v1 --storage $storage `
  --model-dir "$storage/cache/bge-small-zh-v1.5/8399f11f8da998fe932df2684586c92024219d05" `
  --sources knowledge_sources --device cpu --batch-size 16
python -m contract_knowledge verify --version zh-contract-knowledge-v1 --storage $storage
python -m contract_knowledge evaluate --version zh-contract-knowledge-v1 --storage $storage `
  --queries knowledge_eval/queries.json
```

- 目标版本目录 `knowledge/<版本>` 或 `indexes/<版本>` 已存在时 `build` 失败拒绝覆盖；需要重建时使用新版本名和新存储位置。
- 校验和评测同样不会覆盖已有 `evaluation.json`；正式版本已评测，重复执行 `evaluate` 会因子报告已存在而失败退出。
- 评测默认把报告写入 `storage/knowledge/<版本>/evaluation.json`；`--output` 可指定其他路径。
- 以 `storage/tests/05/issue-4/rebuild` 为隔离存储根、指向同一固定模型重新构建，`items.json`、`bm25.json`、`vectors.faiss` 的 SHA-256 与正式版本完全一致；日志和比较记录为 `storage/tests/05/issue-4/logs/knowledge-rebuild.log`、`knowledge-rebuild-compare.json`。官方快照在仓库内，可在断网环境重建。
- 复审核验另以 `storage/tests/05/review-fix/rebuild-final` 为隔离存储根重建并评测：来源快照、`items.json`、`bm25.json`、`vectors.faiss` 的 SHA-256 与正式版本一致；重建 `evaluation.json` 的 39 条查询指标（`results`、`per_query`）与 `queries_file_sha256`（`40a39b2a…de6d`）与正式报告一致。清单差异仅来自构建时间、耗时元数据，以及隔离存储根之外的固定模型目录在 `model.relative_dir` 中记录为绝对路径（正式版本模型位于同一存储根下，记录为相对路径）。日志与比较记录为 `storage/tests/05/review-fix/logs/knowledge-verify-formal.log`、`knowledge-rebuild.log`、`knowledge-verify-rebuild.log`、`knowledge-evaluate-rebuild.log` 与 `knowledge-rebuild-compare.json`。仓库工作区与 HEAD 的知识来源、规则文档/代码及查询集字节 SHA-256 均与上文摘要和正式清单一致；`.gitattributes` 固定来源快照（法规 JSON、示范文本 HTML 与规则快照按记录字节保持 CRLF 或固定字节）及查询集（LF）的仓库字节，避免跨平台换行转换改变摘要。

## 固定查询集与实测结果

固定查询集 [queries.json](../knowledge_eval/queries.json) 共 39 条中文查询，覆盖三类知识与三类合同，标注 1～3 个直接相关条目，其中 8 条带分类/合同类型过滤；文件 SHA-256 为 `40a39b2a6ad80cb82dc86dba5c72077073e2a911e0e0f5177c43b7806a89de6d`。评测指标定义：

- **Recall@5**：每个查询前 5 条结果中命中的相关性标注条目数 ÷ 该查询相关性标注条目总数，再对 39 条查询取宏平均；多标注查询可产生小数。
- **MRR**：首个相关性标注条目在完整排序中的倒数名次，仅在前 10 条内计算，未进入前 10 记 0，再对 39 条查询取宏平均。

正式评测只运行一次，结果来自 `storage/knowledge/zh-contract-knowledge-v1/evaluation.json`（日志 `storage/tests/05/issue-4/logs/knowledge-evaluate.log`）：

| 方法 | Recall@5 | MRR（前 10） | 有命中查询数 | 评测总耗时 |
| --- | ---: | ---: | ---: | ---: |
| BM25 关键词 | 98.72% | 96.15% | 39 / 39 | 951.81 ms |
| BGE 向量（FAISS） | 96.58% | 95.73% | 39 / 39 | 11939.75 ms |
| RRF 混合 | 98.72% | 97.44% | 39 / 39 | 201.93 ms |

上述方法耗时是在一次 CLI 进程中依次评测三组查询的累计毫秒数：向量组包含首次加载 BGE 模型的冷启动时间，混合组在模型已加载后执行，因此不应当作独立的在线吞吐基准。评测 CLI 进程墙钟总耗时为 13.95 秒（含 Python 启动、校验与加载）。

## 资源与耗时

- 硬件/环境：本机 CPU（`CUDA_VISIBLE_DEVICES=-1`，未占用 GPU），Windows，Python 3.11.18，`transformers==4.57.6`、`torch==2.11.0+cu128`（CPU 运行）、`faiss-cpu==1.16.1`、`rank-bm25==0.2.2`、`jieba==0.42.1`。
- 正式构建（`indexes/.../manifest.json` 的 `build`）：`device=cpu`，`batch_size=16`，111 条条目嵌入耗时 2.302 秒，构建内部阶段合计 2.372 秒；构建 CLI 进程墙钟 16.460 秒（含 Python 启动、库导入、模型校验与加载）。隔离重构建 CLI 进程墙钟 15.876 秒，内部嵌入 2.365 秒、构建阶段 2.440 秒；条目、BM25 与 FAISS 文件摘要与正式版本一致。
- 产物体积：条目 155 KB，BM25 词项索引 163 KB，512 维 FAISS 索引 227 KB；模型权重沿用 `storage/cache/bge-small-zh-v1.5/8399f11f8da998fe932df2684586c92024219d05`，未复制到知识目录。
- 测试：设置 `CONTRACT_RISK_TEST_ARTIFACTS=D:/contract-risk-analyzer/storage`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`CUDA_VISIBLE_DEVICES=-1` 后，`python -m pytest -p no:cacheprovider tests/test_knowledge.py tests/test_knowledge_api.py --basetemp D:/contract-risk-analyzer/storage/tests/05/issue-4/pytest-knowledge-final` 13 项全部通过（含 CLI 复现和真实 BGE 与 FAISS CPU 小批量实测）；`tests/test_lab.py` 4 项通过。完整 pytest 在 worktree 内 166 项全部通过（339.76 秒，仅有 jieba 依赖的 pkg_resources 弃用提示），日志见 `storage/tests/05/issue-4/logs/pytest-knowledge.log`、`pytest-lab.log`、`pytest-all.log`。
- 桌面：`python tests/desktop_library.py --test-root .../tests/05/issue-4/desktop --artifact-root D:/contract-risk-analyzer/storage` 通过（真实本机服务 + Edge，三档 1280×720、1366×768、1920×1080，模式切换、过滤、来源回查、无结果、请求失败与详情失败重试），产物与截图位于 `storage/tests/05/issue-4/desktop/desktop-library-j0hwb7v4/`，日志 `desktop-library.log`。`tests/desktop_lab.py` 回归通过，产物目录 `storage/tests/05/issue-4/desktop-lab/desktop-lab-916_k5v7/`，日志 `desktop-lab.log`。
- 前端：`pnpm --dir frontend run typecheck`、`pnpm --dir frontend run build`、`python frontend/preview.py` 全部通过；V2 的 12 个视图及三档桌面检查保持通过，离线 `file://` 知识库页面显示无法连接本机服务的明确错误态，不使用假知识。

## 后端接口与后续复用

职责边界位于文件版本化存储和 `contract_knowledge` 包，无数据库迁移；`backend/app.py` 继续沿用 `artifact_root` 约定（生产 `--artifact-root` 缺省为 `--storage-root`，测试未传时为数据库父目录），没有写死主仓库路径。路由在 `backend/knowledge_api.py`：

- `GET /api/knowledge/items?category=&contract_type=`：返回版本、过滤条件、总数和条目列表（含正文与来源字段）。
- `GET /api/knowledge/search?query=&mode=keyword|vector|hybrid&category=&contract_type=&limit=`：返回排序结果、命中标记、排名/得分、正文和来源；`limit` 1～20，默认 10。
- `GET /api/knowledge/items/{item_id}`：返回条目详情、来源快照摘要与 `source_verified: true`。

供后续 Issue #15（依据核验）与 #17（合同问答引用定位）复用的检索入口：

- Python：`contract_knowledge.searcher.load_searcher(storage_root, version, embedder=None)` 返回 `KnowledgeSearcher`；`search(query, mode='hybrid', category=None, contract_type=None, limit=10)` 返回带 `id`、`body`、`title`、`version`、`clause_anchor`、`applicable_conditions`、`source`（含官方 URL 与快照 SHA-256）、`matched_by`、排名与得分的字典；`get_item(item_id)` 返回 `source_verified`；`list_items(...)` 列出过滤条目。只允许引用返回条目，引用内容须与 `body`/条款锚点一致。
- 错误类型位于 `contract_knowledge.errors`：`IndexMissingError`、`IndexCorruptError`、`SourceInvalidError`、`ModelInvalidError`、`ItemNotFoundError`；后端统一包装为 `{message, code, retryable, trace_id}`。
- 命令行：`python -m contract_knowledge build|verify|evaluate`；`contract_knowledge.evaluation.evaluate_version` 与 `ranking.retrieval_metrics` 可用于后续实验复算。
- 后续 Issue 已在此检索接口上接入依据核验（[受控多智能体审查与依据核验](agents-workflow.md)）、修订（[按需条款修订智能体与修改建议](revision-agent.md)）与合同问答（[合同智能问答与引用定位](contract-qa.md)），系统状态与云端设置见 [系统设置与运行状态](system-settings.md)。真实 DeepSeek 调用仍未在自动化测试中开启（费用 0 元）。

## 已知限制

- **语料范围小且为人工策展**：仅含 2 个法规来源的 70 个条文、3 份官方示范文本的 16 个选段和 25 条本地规则；并非完整法律库，也未覆盖其他合同类型。示范文本选段有空白占位符与特定行业限制（如医疗美容服务），适用条件已在条目中注明，不可脱离条件引用。
- **法规时效**：来源快照日期见上文（法规 2026-12-16、示范文本 2026-12-14）；法规和示范文本可能修订，正式使用前须核对官方最新文本；本项目输出不构成法律意见。
- **评测规模与标注局限**：39 条查询和相关性标注由开发助手按条目内容一次性编写并冻结，未进行多人独立标注或一致性校验；查询与条目措辞相关性较强，且语料规模小，指标偏高，不能外推到开放域法律检索或真实合同问答。未在评测集上反复调参；BGE 固定版本、无查询指令前缀、512 截断和 RRF `k=60` 为预先采用的标准配置，未做额外超参搜索。
- **耗时口径**：向量评测计时包含首次模型加载的冷启动；未做多进程并发、长时吞吐、GPU 或不同批大小的性能对比。CPU 小批量实测仅验证固定模型可离线编码、归一化与 FAISS 检索，未将 GPU 速度计入结果。
- **范围与未实测**：本文件只记录知识库构建与评测；智能问答、依据核验、修订、系统设置已由后续 Issue 接入并记录在各自文档，报告集成由第 6 批 #19 完成。没有 Alembic 迁移；自动化测试未开启真实 DeepSeek 付费调用；没有网页端到端访问官方站点的运行时测试（来源链接由 UI 提供，测试仅核对链接地址与来源字段）；没有在 `storage/runtime` 演示库写入任何测试数据。
