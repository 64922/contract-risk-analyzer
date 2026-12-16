# 分批进度与会话交接

定稿标签 `baseline-v2` 对应 `ec7bfbb`。集成分支 `codex/integration` 从包含执行规范的 `main` 创建。后续以集成分支上本文件的最新记录为准。

## 新会话调用

六轮分批开发均已完成本地验收，等待用户决定是否合并到 `main` 与发布。新会话如需复核或维护，先核对 `checkpoint-06`、GitHub 归档状态、本文件最新交接和本地持久化产物；未经用户明确指令不得推送、合并 `main` 或开始发布。

若历史会话在某一轮中断，需先核对集成分支、已合并提交、GitHub 状态、工作树和持久化产物，只补缺失步骤。若会话在另一台机器上且缺少本地开发分支或数据，先恢复相应成果，不能从 main 重做已验收工作。

## 状态表

| 批次 | GitHub Issue | 状态 | 预定标签 | 交接 |
| --- | --- | --- | --- | --- |
| 1 | #2、#3、#14 | 已验收 | `checkpoint-01` | [第一批交接](#第一批交接) |
| 2 | #5、#6、#7 | 已验收 | `checkpoint-02` | [第二批交接](#第二批交接) |
| 3 | #8、#9、#10 | 已验收（恢复轮独立条款召回 77.27%） | `checkpoint-03` | [第三批恢复交接](#第三批恢复交接) |
| 4 | #11、#12、#13、#18 | 已验收 | `checkpoint-04` | [第四批交接](#第四批交接) |
| 5 | #4、#15、#16、#17、#20 | 已验收 | `checkpoint-05` | [第五批交接](#第五批交接) |
| 6 | #19、#21 | 已验收 | `checkpoint-06` | [第六批交接](#第六批交接) |

状态可记为未开始、进行中、受阻、验收通过待归档、已验收。只有对应标签和验收证据均可核实时才认定本批完成。每轮主智能体更新上表和下一轮说明，按下方格式追加记录，保留前轮历史。技术细节见[执行规范](execution-policy.md)，任务范围见[批次计划](batch-plan.md)。

## 交接记录模板

- 批次、日期、起点提交、集成分支、已合入的 Issue 与对应提交、预定或已核实的标签。
- 验收命令与结果、未运行项及原因、代码审查发现与修复、桌面回归对照。
- 环境及迁移变化、数据版本、运行编号、持久化相对路径、哈希和重载结果。分开记录真实与模拟验证，敏感内容不进仓库。
- GitHub 留言和关闭状态、未完成项、阻塞原因与恢复命令、工作树清理情况。
- 后续批次及资源注意事项。最后一批记录总体结论和遗留风险，等待用户决定是否合并。

## 第一批交接

2026 年 12 月 14 日开始，12 月 15 日完成技术验收。集成分支为 `codex/integration`，起点为 `533dc4a5c4f095cbe16d038a27e561d310552ff1`，通过技术验收的代码为 `2df8a8fef6858bbd6b3fbe1ff38e4af2cc3b0ed3`。GitHub 已核对三项均是 Spec #1 的原生子任务，均无阻塞。

| Issue | 实现提交 | 合并提交 | 交付行为 |
| --- | --- | --- | --- |
| #2 | `575c4f0` | `3656b13` | 回环地址上的工作台支持中文 TXT 预览、主体和立场确认、保存及重启读取。未确认的草稿在进程内限量暂存，确认和原件持久化使用同一事务。 |
| #3 | `72ff468` | `3101021` | 构建公开示范文本和仿真中文合同，输出实体 BIO、全局字符跨度、多标签条款、分组划分和质量报告。 |
| #14 | `7752fe3` | `98c9f61` | 提供默认关闭的 DeepSeek 入口、脱敏后出站、并发下的持久化 20 元预算和失败降级。 |

### 审查和测试

- 用 `code-review` 分别审查工程规范及 Spec 履约。修复 `653f0fc` 经 `2df8a8f` 合入。覆盖未识别主体字段外发、发送前取消占用预算、首页仿真统计与实际记录的区分、请求竞态、响应校验与列表重试、未确认原件留存、官方文本违约漏标、语料清单校验和 pytest 误收集产物。真实 TXT 确认页复用 V2 云端增强控件及布局，当前控件显示未接入。
- Python 3.11.18 的 `contract-risk` 环境运行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/01/integration/pytest-final`，37 项通过，其中云端 23 项、语料 10 项、文档 4 项。文档测试覆盖 Alembic 初始化、再次启动迁移、确认幂等与重启读取。此批首次建立数据库，暂无上一批 schema 或存量数据迁移。 `python -m pip check` 通过。
- Node.js v24.15.0、pnpm 11.25.0 运行 `pnpm --dir frontend run typecheck`、`pnpm --dir frontend run build` 和 `python frontend/preview.py` 均通过。V2 的 12 个视图通过 1280×720、1366×768、1920×1080 的交互及布局检查。冻结目录与 `baseline-v2` 无差异，39 个冻结验收文件与 SHA-256 清单一致。
- `python tests/desktop_import.py --test-root D:/contract-risk-analyzer/storage/tests/01/final` 通过。Edge 使用真实文件上传和本机服务，验证非法输入重选、列表响应异常后重试、保存、重启后读取和过期响应保护。文件为人工编写的测试合同。截图与日志位于 `storage/tests/01/final/desktop-p_ew1ff0/`。生产构建日志为 `storage/tests/01/final/vite-build.log`。
- `git -c core.whitespace=cr-at-eol diff --check 533dc4a...HEAD` 通过，选项沿用定稿前端已跟踪的 CRLF 行尾。仓库未配置独立 precheck 或 lint。Vite 有依赖模块指令与分块体积告警，Starlette 有测试客户端弃用告警。

### 语料和资源

- 正式语料为 `storage/datasets/zh-contracts-v2/`，随机种子为 `20261214`。市场监管部门公开模板 3 份，仿真 216 份，训练、验证、独立测试为 75、72、72 份。验证和独立测试来自隔离的仿真家族。文档和条款跨集近重复候选均为零，人工和独立模型复核均为零。初建的 `zh-contracts-v1` 原样保留。
- 用 `python -m contract_corpus verify D:/contract-risk-analyzer/storage/datasets/zh-contracts-v2` 重载 219 份。再以同版本、同随机种子和冻结的 `sources/` 断网重建到 `storage/tests/01/integration-corpus-v2-rebuild/`，清单摘要一致。复现步骤和来源见 [中文合同数据集文档](../contract-corpus.md)。
- v2 的 SHA-256 分别为 `manifest.json` 的 `1534061c7474374ccd0d8b9d7aa693bbc1893cfeae71e339bebe6d9fdef204d5`、`documents.jsonl` 的 `5341c4e9f8e0f984d5fbb5050b93fa3b12da068b4f55f8cc0d1066aa206b77f5`、`quality.json` 的 `110044a31ab1bb11772e51910ec9db21c8510c52dfe4d51f8df5ec7425b7e892`。数据目录在 Git 忽略范围内。
- 云端测试使用模拟 HTTP 传输验证出站载荷、无密钥和关闭时零外发、脱敏失败、并发预算、核销、超时、取消和重试。测试费用为 0 元，真实云端调用尚未验收。真实 TXT 链路以保存和读取结束。模型训练和 GPU 作业未启动。

### 归档状态

2026 年 12 月 15 日在 GitHub 逐项留下验收记录并回读状态。[#2](https://github.com/64922/contract-risk-analyzer/issues/2#issuecomment-7705665265)、[#3](https://github.com/64922/contract-risk-analyzer/issues/3#issuecomment-7705668225)、[#14](https://github.com/64922/contract-risk-analyzer/issues/14#issuecomment-7705671693) 均为已关闭，[父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1) 仍开放。

代码与检查点仅在本地。带注释的 `checkpoint-01` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-01^{commit}'` 核验。三个 Issue 工作树和审查修复工作树已确认干净、验收提交均在集成历史中，随后解除关联并移除。持久语料和隔离测试产物保留于主仓库的 `storage/`。

第二批须等待用户下一次调用。届时从 `codex/integration` 核验 `checkpoint-01` 的祖先关系以及 #5、#6、#7 的 GitHub 状态，再开始。

## 第二批交接

2026 年 12 月 15 日在 `codex/integration` 完成本批技术验收。起点 `1408aee62aa840e53edae4f7391c51343ec30a7d` 对应 `checkpoint-01`，技术验收提交为 `66b3b47f3cb00c22067818b5373bd56fd16154be`。GitHub 已核对 #5、#6、#7 均为 Spec #1 的原生子任务，三项唯一直接前置 #2 已关闭并通过第一批验收。三个 Issue 均可开始，因共用确认、归档与迁移接口，先合入 #5，再合入 #6 和 #7。

| Issue | 任务分支提交 | 合并提交 | 交付行为 |
| --- | --- | --- | --- |
| #5 | `9e75137` | `98cbe48` | 解析文本型 PDF、DOCX 和 TXT，保留章节、可读表格及页码或段落锚点。规范化及重叠窗口证据可回查原文。原始 PDF 可预览，DOCX 和 TXT 可下载。 |
| #6 | `6132351`、`f88287c` | `8370443` | 首页与档案读取持久记录，支持筛选、排序、重开、按新立场独立重审及确认删除。共享原件在最后一条引用删除时清理。 |
| #7 | `7a5f239` | `1bc834c` | V2 进度页通过 SSE 展示真实状态、输出和耗时，可断线重连、刷新、重新打开、取消与有限重试。 |

### 审查和验收

- 对 `1408aee...1bc834c` 完成工程规范和需求两轴审查。修复 `24f0e12` 经 `66b3b47` 合入。回归覆盖确认与删除交错、重审标识归属、同一数据库的跨进程独占、活动 SSE 的关停边界、上传并发与解析资源限制、嵌套 DOCX 表格、重叠分段证据遗漏、历史工作流恢复和本地部分结果。真实阅读页沿用 V2 控件并显示未就绪状态，首页风险数量读取持久化指标。
- 使用 `contract-risk` Python 3.11.18 执行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/02/integration/pytest-final`，57 项全部通过。`python -m pip check` 通过。仓库暂无独立 precheck 或 lint。pytest 有一条既有 Starlette `httpx` 弃用提示。
- Node.js v24.15.0、pnpm 11.25.0 下，`pnpm --dir frontend run typecheck`、`pnpm --dir frontend run build` 通过。Vite 仍有依赖模块指令及分块大小提示，日志为 `storage/tests/02/integration/vite-final.log`。
- `python frontend/preview.py` 通过全部 12 个 V2 视图及 1280×720、1366×768、1920×1080 三档桌面检查。`git diff --exit-code baseline-v2 -- docs/ui-v2` 通过，58 个冻结验收文件的 SHA-256 一致。`git -c core.whitespace=cr-at-eol diff --check checkpoint-01...HEAD` 通过。
- Edge 使用真实本机服务运行 `tests/desktop_import.py`、`tests/desktop_parsing.py` 和 `tests/desktop_archive.py`，三项均以 `storage/tests/02/integration/final-desktop/` 为隔离根目录。结果分别在 `desktop-1674yih0/`、`parsing-hqsh93lx/`、`desktop-archive-r2w3d9ej/`，包含测试合同、日志和截图。浏览器在宿主无头模式验证，沙箱内 Edge 的 Crashpad 启动失败。
- 通过实际 CLI 在两个端口尝试使用同一隔离存储。第二进程被拒绝，首个服务持续可用，退出后可重启。证据在 `storage/tests/02/integration/singleton-x2ga7tog/`。使用可控慢步骤保持真实 SSE 连接，触发 CLI 所用服务器的关停，观测 2.59 秒退出。复现脚本 `verify-singleton.py`、`verify-sse-shutdown.py` 与日志目录 `sse-shutdown-kg5kohij/` 均位于 `storage/tests/02/integration/`。

### 迁移、资源和限制

- Alembic 新增 `0002_document_parsing`、`0003_review_snapshots` 与 `0004_review_workflow`。`storage/tests/02/integration/upgrade-0001/verify-upgrade.py` 验证由第一批 API 创建的隔离库升级到 `0004`、再次启动、保留既有记录并通过 SQLite 完整性和外键检查。原始旧库的 SHA-256 为 `4eb8ec61aae289bc151edd5e342f89372cd2e413188ab3bdddc9cb40c3401878`。无独立存量数据搬迁。PDF 和 DOCX 解析依赖分别为 `pdfplumber==0.11.8` 与 `python-docx==1.2.0`。
- PDF 和 DOCX 上传上限 8 MiB，PDF 最多 200 页，TXT 上限 1 MiB。PDF 表格提取覆盖能检测到边框的文本表格。扫描件需先转换为文本型 PDF。审查最多等待 8 项、执行 1 项，每个实际步骤限时 20 秒，失败最多重试两次。
- 文档校验及结果整理实际执行，其余分析节点显示跳过，结果为部分完成。风险与处理决定尚未生成，相关指标显示未就绪。隔离测试中的强制失败和超时通过可控步骤产生。本批未运行 GPU、训练或付费服务，费用为 0 元，未写入演示库。

### 归档状态

2026 年 12 月 15 日已逐项留言并回读状态。[#5](https://github.com/64922/contract-risk-analyzer/issues/5#issuecomment-7722986577)、[#6](https://github.com/64922/contract-risk-analyzer/issues/6#issuecomment-7722988112) 和 [#7](https://github.com/64922/contract-risk-analyzer/issues/7#issuecomment-7722989951) 均已关闭，[父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1) 仍开放。代码和检查点仅在本地。

三个任务工作树与审查工作树的提交均已核对在集成历史中，工作树干净并已解除关联和移除。测试产物保留在主仓库的 `storage/`。带注释的 `checkpoint-02` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-02^{commit}'` 核验。

第三批仅在用户下一次调用后开始。届时先核对第一批语料版本、隔离结果和 `checkpoint-02` 的祖先关系，再按批次计划串行分配 GPU。

## 第三批交接

2026 年 12 月 15 日在 `codex/integration` 执行第 3 批，起点 `bb979184e277c8ada1911f632854ffec1826d3a2` 对应 `checkpoint-02`。GitHub 原生依赖已核对，#8 和 #9 的前置 #3 已关闭，两项实际训练及重载通过、合入集成分支后才启动 #10。

| Issue | 实现提交 | 合并提交 | 交付行为 |
| --- | --- | --- | --- |
| #8 | `ea957da`、`40bc8bf`、`a366687` | `cc9e3c3` | CPU 规则基线及 CUDA BiLSTM-CRF 训练、验证集选取最佳权重和离线重载。 |
| #9 | `596ac6c` | `a8b292a` | 同一预训练 MacBERT 编码器的 Softmax 与 CRF 输出头，使用相同数据和训练设置完成两组 CUDA 微调。 |
| #10 | `7eccc48`、`c745224` | `e47174d` | 统一实体评估、七类多标签条款识别及验证集选型锁定。正式独立测试未达标。 |

### 语料与实验

- 原冻结目录及其第一批重建副本均返回 Windows 访问拒绝。用第一批保留的 `storage/tests/01/issue-3/sources/` 离线重建至 `storage/tests/03/recovered/zh-contracts-v2/`。`contract_corpus verify` 重载 219 份，训练、验证、独立测试分别为 75、72、72 份。其 manifest、documents、quality 的 SHA-256 与第一批记录完全一致，文档和条款跨集合近重复候选均为零。独立测试合同来自隔离的仿真家族，程序复核 72/72，真实人工及独立模型复核各为 0/72。
- Python 3.11.18、PyTorch 2.11.0+cu128、Transformers 4.57.6、scikit-learn 1.8.0 和 safetensors 0.7.0。RTX 4060 Laptop 的总显存为 8188 MiB，驱动 610.88。实验串行使用同一块 GPU，训练随机种子统一为 20261214。无云端推理或付费调用。
- MacBERT 编码器固定版本为 `a986e004d2a7f2a1c2f5a3edef4e20604a974ed1`。源权重 SHA-256 为 `db0506d985574b80c33eec1cf13bd4c130585568753175871095ca13dbad9e23`，与上游 LFS 元数据一致。模型和分词器的本地缓存位于 `storage/cache/macbert/<版本>/`。[公开 MacBERT 编码器](https://huggingface.co/hfl/chinese-macbert-base/tree/a986e004d2a7f2a1c2f5a3edef4e20604a974ed1)
- 四组验证集实测及最佳权重见下表。耗时为训练和验证记录的轮次合计，规则行只计 CPU 验证。GPU 峰值使用框架实际分配值，两组 MacBERT 的峰值保留显存均约 1.98 GiB。两组使用 128 字符窗口、32 字符重叠、批大小 8、累积 2、FP16 混合精度及梯度检查点。BiLSTM 的首轮试训发现 cuDNN 展平权重视图不能直接保存，复制独立 CPU 张量后，重新试训和正式训练均顺利保存并重载。

| 运行编号 | 最佳轮次 | 验证集实体 Micro-F1 | 耗时 | 显存峰值 |
| --- | ---: | ---: | ---: | ---: |
| `rules-v2` | — | 66.67% | 0.07 秒 | CPU |
| `bilstm-v2` | 6 / 15 | 88.89% | 16.41 秒 | 98.65 MiB |
| `batch03-macbert-softmax` | 3 / 6 | 93.33% | 60.43 秒 | 约 1.85 GiB |
| `batch03-macbert-crf` | 4 / 6 | 92.22% | 100.65 秒 | 约 1.85 GiB |

- 每组的 `storage/experiments/<运行编号>/metrics.json` 记录参数、轮次损失和验证集指标。BiLSTM 另存 `epochs.jsonl`。三组权重位于 `storage/models/<模型>/<运行编号>/`，按表顺序（除规则）SHA-256 为 `0722592556ca31e03baf500113cff4af9177ac11001b3e2cfa59df266ea8c595`、`00188538e950368c20769cdd2018d48e5b38cbbce1db086ed32b12a6e00dcb68`、`f5f7cd0e1fa3e6c92d41783ba0c9cfd2decb56138584bc2f59501544d89e10bf`。三组均在 CPU 上核对重载和 Unicode 原文切片。新样本中 BiLSTM 的主体和金额、Softmax 的主体和比例仍出现语义边界误差。

### 训练复现

在集成工作树根目录使用 `contract-risk` Python 3.11。第一次运行时安装下方依赖，选择新的运行编号，并把公开 MacBERT 源文件放入固定版本的缓存目录。现有复现产物位于上表所列目录。

```powershell
python -m pip install torch==2.11.0+cu128 --index-url https://download.pytorch.org/whl/cu128
python -m pip install transformers==4.57.6 scikit-learn==1.8.0 safetensors==0.7.0
$storage = "D:/contract-risk-analyzer/storage"
$dataset = "$storage/tests/03/recovered/zh-contracts-v2"
$revision = "a986e004d2a7f2a1c2f5a3edef4e20604a974ed1"
$encoder = "$storage/cache/macbert/$revision"
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
$env:CUBLAS_WORKSPACE_CONFIG = ":4096:8"
python -m contract_nlp rule-baseline --dataset $dataset --storage $storage --run-id replay-rules
python -m contract_nlp train-bilstm --dataset $dataset --storage $storage --run-id replay-bilstm --device cuda --seed 20261214 --epochs 15 --batch-size 32
foreach ($head in "softmax","crf") {
    python -m contract_nlp.train_macbert --dataset $dataset --storage $storage --encoder $encoder --encoder-revision $revision --head $head --run-id "replay-macbert-$head" --epochs 6 --device cuda
    if ($LASTEXITCODE -ne 0) { throw "$head 训练未通过" }
}
```

### 桌面回归

- `pnpm --dir frontend run typecheck`、`pnpm --dir frontend run build` 和 `python frontend/preview.py` 通过。V2 的 12 个视图均通过 1280×720、1366×768、1920×1080。冻结源码包及快照的 58 个 SHA-256 全部一致。与 `checkpoint-02` 比较，前端、定稿、原版桌面测试均无差异。
- 最终原版 Edge 回归的 `tests/desktop_parsing.py`、`tests/desktop_archive.py`、`tests/desktop_import.py` 均通过。截图和日志位于 `storage/tests/03/final-desktop/`。此前在 `checkpoint-02` 与集成工作树均复现 TXT 进度页从大窗口切至 1280×720 后的节点裁切，断言在 30 秒后超时。失败时容器右边界约为 937 px、最右节点约为 1306 px。原始断言和超时未经修改，诊断截图见 `storage/tests/03/desktop/diagnostic.png`。最终三档原版回归通过，保留本次发现作为已存在的偶发问题。
- Vite 报既有依赖模块指令及分块大小提示。暂无独立 precheck 或 lint，未涉及数据库 schema、数据迁移或演示库写入。

### 双轴代码审查

- 对 `checkpoint-02...e47174d` 分别审查工程规范与 Spec。修复提交 `42b004f` 统一 MacBERT 运行编号和 Git 提交解析，核验正式训练报告的完整轮次、最佳轮次及同编码器的可比配置。独立评估在读取测试集前取得每次运行的进程锁，发布前重新核验数据和模型摘要，并原子生成完整报告。已验证异常退出会释放进程锁。
- 条款结果保留规则、语义模型及扩展规则来源，同时保留同段多类和内含实体。回归覆盖唯一位置配对、篡改锁记录、训练记录不完整、两组参数不一致、重复评估、输入在执行中被替换和不覆盖已有报告。BiLSTM 实验文档改用实际验收的 15 轮。

### 正式独立评估

技术代码和评估源码锁定于 `c70f9cda6d2637a12779d4be3eef2e20229c6908`。先在训练集拟合字符 TF-IDF 与七个逻辑回归分类器，再比较验证集候选。规则与分类器并集、阈值 0.5 的验证集召回率为 100.00%（504/504），精确率 75.00%，F1 85.71%。实体模型按验证集严格 Micro-F1 选中 MacBERT + Softmax。实体输入统一使用金标条款分段，条款识别从完整原文逐行分段后以字符位置精确匹配标准条款 ID 和类别。训练、选型和规则调整未使用独立测试原文或明细标注。

按 [评估文档](../nlp-evaluation.md) 使用已有三组正式权重，`lock` 的运行编号为 `batch03-final-evaluation`，设备为 CPU 双线程。核对锁摘要后仅运行一次正式评估。

```powershell
$storage = "D:/contract-risk-analyzer/storage"
$dataset = "$storage/tests/03/recovered/zh-contracts-v2"
$locked = "50780a199ccaed9ce6357c3401a5ace4ad6b724d0f8749a6e7ffc3d5f67c3b3e"
python -m contract_nlp.evaluation evaluate --dataset $dataset --storage $storage --run-id batch03-final-evaluation --lock-sha256 $locked
```

已存在的正式报告不会被覆盖。命令实际退出码为 2。全部指标、分类和合同类型分组见 `storage/experiments/batch03-final-evaluation/test.json`，SHA-256 为 `b563d498a50ff0c6122c8db1b426dbdf0515fe7b20b50f20e64997031691c2da`。同目录的 `validation.json` SHA-256 为 `33aa975da81027cf667ad909af8ac50e898b896432fed3884f1cbbf34d8add67`，`clause-model.json` SHA-256 为 `65f7074f628b8248373EAFC5C970BD2540E2FBE18A039D8ACD537AA4C80CA818`。审查前的 `storage/experiments/batch03-evaluation/` 为验证集试跑记录，未运行独立测试。

| 实体方法 | 精确率 | 召回率 | 严格 Micro-F1 | 平均每份合同 |
| --- | ---: | ---: | ---: | ---: |
| 规则基线 | 100.00% | 50.00% | 66.67% | 0.10 ms |
| BiLSTM-CRF | 86.11% | 75.35% | 80.37% | 15.09 ms |
| MacBERT + Softmax | 95.64% | 87.50% | 91.39% | 490.98 ms |
| MacBERT + CRF | 95.24% | 83.33% | 88.89% | 514.93 ms |

独立测试有 72 份合同和 576 个标准实体。关键条款唯一配对命中 316/528，精确率 81.44%，召回率 **59.85%**，F1 69.00%。距离 65% 底线约 5.15 个百分点。阶段验收受阻。

### 集成测试与归档状态

- 集成分支运行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/03/pytest-final`，69 项全部通过，仅有既有 Starlette 弃用提示。日志为 `storage/tests/03/logs/pytest-final.log`。`python -m pip check` 和 `git -c core.whitespace=cr-at-eol diff --check checkpoint-02...HEAD` 均通过。审查修复由 `c70f9cd` 合入。最终桌面测试见上文。
- 按执行规范保留本次失败报告，提交受阻交接作为本地 Git 恢复点。未创建 `checkpoint-03`，最近验收标签仍为 `checkpoint-02`。GitHub 回读确认父任务 #1 及 #8、#9、#10 均开放，本轮未留言、关闭或推送。
- 四个已合并的临时工作树经核对干净，已解除关联并移除。提交和分支均保留。运行结束后无本轮 GPU 作业，数据、权重、锁和评估产物都保留在主仓库 `storage/`。
- 第 3 批恢复时复用已验收的训练产物和锁定证据。分析与修改仅使用训练和验证数据。独立测试报告保留原样，不据其中的样本或统计编写规则、选型或调参。第 4 批等待第 3 批通过及用户后续指令。

## 第三批恢复交接

2026 年 12 月 15 日在 `codex/integration` 完成第 3 批恢复轮。第 3 批起点 `bb979184e277c8ada1911f632854ffec1826d3a2` 对应 `checkpoint-02`，恢复起点 `ddea296`。恢复轮只在新的隔离工作树和运行编号中开展 #10 修复，开发诊断、规则、超参比较、选型和正式锁定均未读取独立测试划分；原 `storage/experiments/batch03-final-evaluation/` 的 lock、validation、clause-model 和 test 摘要保持原样（依次为 `50780a199ccaed9ce6357c3401a5ace4ad6b724d0f8749a6e7ffc3d5f67c3b3e`、`33aa975da81027cf667ad909af8ac50e898b896432fed3884f1cbbf34d8add67`、`65f7074f628b8248373eafc5c970bd2540e2fbe18a039d8acd537aa4c80ca818`、`b563d498a50ff0c6122c8db1b426dbdf0515fe7b20b50f20e64997031691c2da`）。

| 提交 | 说明 |
| --- | --- |
| `5540015` | 在运行候选前固定第 3 批恢复开发协议：6 个按来源与模板家族隔离的留一家族折、共同对照、分段/分类诊断口径、预声明阈值与选型规则。 |
| `e85afd3` | 增加开发诊断/比较命令、固定本地 MacBERT 条款向量与七个独立逻辑回归头、条款模型 JSON 与编码器指纹；扩展评估锁与评估入口。 |
| `44cd231` | 按独立双轴审查修复：条款预测复用已加载编码器、开发缓存按编码器版本与预处理目录隔离并原子写入、开发选型校验协议/清单/编码器/头配置/规则重算/负责人和原报告摘要、诊断分开配对与条款口径并输出未对齐段、补充回归测试。 |
| `efc7a47` | 合入 #10 关键条款召回恢复候选。 |
| `522f117` | 合入第三批恢复审查修复，即正式锁定代码提交 `522f117d6971090ccbae9697f7b22fd5bdf068f9`。 |

### 开发诊断与选型

- 开发协议见 [第 3 批恢复开发协议](batch03-recovery-dev.md)。开发折清单 SHA-256 为 `9c6061075715ef975795ee800c755bd0417511d8c6c56d4287cbf60cb2b5d722`；6 个仿真家族各留出完整家族（每折 24 份、168 个标准配对，折内训练 123 份），原验证集为共同对照。3 份官方文本保持训练角色。命令和产物在 `storage/experiments/batch03-recovery-dev-diagnostic-03/`（`diagnostic.json` SHA-256 `97227323d80be72017cb9e6357270a29200318d83e50ddcea2d128c2e05fbb3c`）和 `storage/experiments/batch03-recovery-dev-compare-03/`（`comparison.json` SHA-256 `eab92dcfb9327dc00f3772da7ee199e0eca9f5114c1be02675b8c56ab41a1e2f`）。
- 原方案复算原验证集仍在摘要 0.5 下得到 504/504 命中、672 个预测配对（精确率 75.00%、召回率 100.00%、F1 85.71%），一致复现旧记录。开发折上逐行分段的标准条款-类别配对覆盖 1008/1008（未覆盖 0）；936 个标准条款中 48 个未逐行对齐，均为 `lease-residential` 和 `sales-equipment` 各 24 份的跨行无标签标题/主体条款段，有标签标准条款跨度 100% 对齐。旧规则并集在家族折的缺口是分类漏检 124、分类误检 192，分段不是主因，因此未构造 B；固定 MacBERT 向量候选已超过开发安全余量，未启用 D。
- 固定编码器版本 `a986e004d2a7f2a1c2f5a3edef4e20604a974ed1`，源权重 SHA-256 `db0506d985574b80c33eec1cf13bd4c130585568753175871095ca13dbad9e23`，特征为条款文本均值池化并 L2 归一化，缓存在 `storage/cache/clause-features/<版本>/mean-l2-max512/<文本 SHA-256>.npy`（1057 条训练/验证文本）。线性头超参（标准化特征、`C=3.0`、正类权重 6.0、最多 3000 轮、随机种子 20261214）仅在开发折比较后固定，探索记录在 `storage/tests/03/recovery-work/`；阈值只比较预声明的 0.5、0.3、0.2，未使用独立测试。
- 开发比较按协议选中 `macbert_classifier_0.5`：6 折汇总命中 976/1008，精确率 88.81%，召回率 **96.83%**，F1 92.64%；原规则并集对照为 884/1008，精确率 82.16%，召回率 87.70%，F1 84.84%。6 折中 5 折召回不低于对照，汇总召回和 F1 均高于对照，达到开发安全余量。原验证集共同对照（仅在原始训练划分 75 份上拟合）命中 408/504，精确率 85.71%，召回率 80.95%，F1 83.27%；开发折结果偏乐观，已在交接中披露。错误归纳和脱敏样例见 `storage/tests/03/recovery/dev-error-analysis.md` 与 `.json`。

### 正式锁定与独立评估

- 按 [评估文档](../nlp-evaluation.md) 在集成提交 `522f117` 上使用新运行编号 `batch03-recovery-01` 构建锁定。锁记录 SHA-256 为 `508b4a54f834900772ab43b43d91bff045a1d31d3815867453b2f8d383c86ce6`，验证报告 SHA-256 为 `ec0cf107f3ebe2dd5a0236ef698f4aac14f181fc9b6e27039859bb93bbebf5ca`，条款模型 SHA-256 为 `0dce83b6f5938c7c134db480b22747d0a743ea80e7b776334aa38d11614b36c0`。同一目录保留 `lock.json`、`validation.json`、`clause-model.json` 和 `test.json`；实体三组正式运行编号仍为 `bilstm-v2`、`batch03-macbert-softmax`、`batch03-macbert-crf`，三组权重摘要、训练报告和实体预测结果与旧正式报告一致，原验证集摘要也通过锁定校验。
- 开发选型记录（含负责人、未查看新独立结果的时点、协议、开发清单、原独立报告保留摘要、编码器/头配置和规则重算）写入锁记录。仅执行一次已锁定独立评估，命令实际退出码为 0（达标）。全部指标、分类和合同类型分组见 `storage/experiments/batch03-recovery-01/test.json`，SHA-256 为 `f75bf362f9c53d8807fa44aaacf98a8c421953e5fd83224691a72e748140843b`。

| 关键条款（独立测试） | 命中 / 标准 / 预测 | 精确率 | 召回率 | F1 |
| --- | ---: | ---: | ---: | ---: |
| 总体（72 份，528 个标准配对） | 408 / 528 / 553 | 73.78% | **77.27%** | 75.49% |
| sales | 168 / 192 / 191 | 87.96% | 87.50% | 87.73% |
| service | 96 / 168 / 122 | 78.69% | 57.14% | 66.21% |
| lease | 144 / 168 / 240 | 60.00% | 85.71% | 70.59% |

七类条款：PAYMENT 96/96/96（P 100%、R 100%、F1 100%）；PERFORMANCE 72/72/144（50%、100%、66.67%）；ACCEPTANCE 0/72/25（0%、0%、0%）；BREACH 72/72/72（100%、100%、100%）；CONFIDENTIALITY 48/72/96（50%、66.67%、57.14%）；TERMINATION 48/72/48（100%、66.67%、80%）；DISPUTE 72/72/72（100%、100%、100%）。`passes_recall_floor=true`，分母 528 非零。召回率高于 65% 底线约 12.27 个百分点，低于 80% 努力目标约 2.73 个百分点。实体四组严格 Micro-F1 与旧独立报告完全一致（规则 66.67%、BiLSTM-CRF 80.37%、MacBERT + Softmax 91.39%、MacBERT + CRF 88.89%），选中实体仍为 MacBERT + Softmax。复核范围仍为程序校验和零人工/独立模型复核，局限与验证/测试独立模板家族说明沿用评估文档。

### 恢复轮验收与审查

- 独立双轴审查覆盖 `checkpoint-02...efc7a47` 并重点复看 `5540015`、`e85afd3` 及对原第三批审查修复的影响。修复提交 `44cd231` 经 `522f117` 合入，补齐编码器复用、缓存隔离/原子写入、选型溯源与规则重算、诊断口径分离与未对齐段、负责人/原报告摘要和回归测试。审查确认未发现开发过程读取独立测试或范围蔓延。
- 集成环境 `contract-risk` Python 3.11.18 运行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/03/recovery/pytest-final -q`，94 项全部通过，仅有既有 Starlette 弃用提示；日志 `storage/tests/03/recovery/pytest-final.log`。`python -m pip check` 通过；`git -c core.whitespace=cr-at-eol diff --check checkpoint-02...HEAD` 通过。
- Node.js v24.15.0、pnpm 11.25.0 下 `corepack pnpm --dir frontend run typecheck`、`corepack pnpm --dir frontend run build` 和 `contract-risk` 的 `python frontend/preview.py` 均通过，12 个 V2 视图全部 OK；日志 `storage/tests/03/recovery/{typecheck,build,preview}.log`。`git diff --exit-code baseline-v2 -- docs/ui-v2` 通过，V2 定稿源码和快照未改动。暂无独立 precheck 或 lint；无 schema 或数据迁移变化。
- 使用 `contract-risk` 环境 Python 直接运行原版 Edge 回归 `tests/desktop_import.py`、`tests/desktop_parsing.py`、`tests/desktop_archive.py`，均通过，产物位于 `storage/tests/03/recovery/final-desktop/`（`desktop-fglb5we3`、`parsing-vhqb_jos`、`desktop-archive-56jrwost`）；日志为同目录 `desktop_*.log`。早期 `conda run` 包装在服务就绪 0.2 秒探测处触发既有超时，改用该环境 Python 直接执行后原版断言全部通过。
- 运行结束后无本轮训练或 GPU 作业；已清理第 2 批遗留的空转 pytest 进程。

### 归档状态

2026 年 12 月 15 日在 GitHub 按依赖顺序留言并回读状态：[第 8 项留言](https://github.com/64922/contract-risk-analyzer/issues/8#issuecomment-7729224549)、[第 9 项留言](https://github.com/64922/contract-risk-analyzer/issues/9#issuecomment-7729226019)、[第 10 项留言](https://github.com/64922/contract-risk-analyzer/issues/10#issuecomment-7729227465)，#8、#9、#10 均已关闭；[父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1) 保持开放。代码、标签和检查点仅在本地，未推送。

两个恢复轮工作树（`codex/issue-10-recovery`、`codex/batch-03-recovery-review`）的提交均已在集成历史中，工作树干净并已解除关联和移除；分支保留。旧 `storage/experiments/batch03-final-evaluation/` 保持原样，新锁、报告、日志和开发证据保留在主仓库 `storage/`。带注释的 `checkpoint-03` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-03^{commit}'` 核验。第 4 批须等待用户另行指令，不在此轮启动。

## 第四批交接

2026 年 12 月 16 日在 `codex/integration` 完成本地验收。起点 `4060100ce8260efcbbaaabdb655813ece35b63b1` 对应 `checkpoint-03`，验收代码为 `3b7d74c52494fdc3c7d8f8a883c5d6a584972a28`。GitHub 原生依赖已核对，#5 和 #10 均已关闭。#11 → #12 → #13 依次在本地验收合入，#18 独立合入。

| Issue | 实现提交 | 集成提交 | 验收内容 |
| --- | --- | --- | --- |
| #11 | `5b8cca8`、`dbd7bd1`、`df49bc1`、`4dc250c`、`b992182`、`d4685a3` | `f5461aa`、`a7a357d`、`cbf454c` | TXT、DOCX 和 PDF 的本机锁定模型推理，主体、角色与合同类型确认及更正，要素双向定位、原件和重审结果隔离。 |
| #12 | `4d0cd9e`、`83794d7`、`276582f` | `910737d` | 通用、买卖、服务、租赁共 25 条规则，覆盖正常、边界、冲突与缺失情形。未确认角色与缺模型时说明跳过范围。 |
| #13 | `c0a26c2` | `738390b` | 按原文条款、主体、风险类别融合，保留证据及算分明细。原文双向定位、筛选排序、忽略恢复与历史采纳记录可验证。 |
| #18 | `8984dbf`、`e0e4bb7` | `bd355f9` | 实验总览、冻结语料及 12 个 BIO 样本可追溯，竞技场对同一自定义文字执行四种本机方法。 |

独立双轴审查覆盖 `checkpoint-03...738390b`。`f23a0cc` 修复旧任务恢复缺入参、模型锁权限异常、标准安装缺 `safetensors`、缺失核查范围和相关章节混淆、否定语句误触发、同一编号条款跨行重复计分、大写金额规范化、违约金支付掩盖付款缺失，以及角色未识别却显示完整覆盖。真实模型重审测试改为核对同一次审查结算后的快照、分数和原件。修复由 `3b7d74c` 合入并重跑阶段验收。

### 验收证据

- Python 3.11.18 `contract-risk` 环境设置 `CONTRACT_RISK_TEST_ARTIFACTS` 为主仓库 `storage` 的绝对路径，令 `HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`，运行 `python -m pytest -p no:cacheprovider --basetemp <隔离目录> -q`。宿主环境 **153 项全部通过**，耗时 328.56 秒，Starlette 弃用提示 1 项。默认沙箱对锁文件的 ACL 拒绝导致 4 条真实模型用例失败，日志为 `storage/tests/04/final-3b7d74c/pytest.log`，可读取锁的宿主复跑日志为同目录 `locked-suite/pytest.log`。`python -m pip check` 通过。
- pnpm 11.25.0 下 `pnpm --dir frontend run typecheck`、`pnpm --dir frontend run build` 通过。Vite 报已有依赖指令及分块大小提示。无独立 precheck、lint 命令。`git -c core.whitespace=cr-at-eol diff --check checkpoint-03...3b7d74c` 和 `git diff --exit-code baseline-v2 -- docs/ui-v2` 均通过。
- 构建后用 `python frontend/preview.py` 通过全部 12 个定稿视图。`tests/desktop_import.py`、`desktop_parsing.py`、`desktop_archive.py`、`desktop_extraction.py`、`desktop_lab.py`、`desktop_risks.py` 的 Edge 回归均通过。每项使用 `--test-root <隔离绝对目录>`，提取和实验中心另使用 `--artifact-root <storage绝对路径>`。桌面定稿对照为 1280×720、1366×768 和 1920×1080，产物与各项日志在 `storage/tests/04/final-3b7d74c/`。
- 以真实文件、锁定模型及关闭云端的设置验证抽取与规则，模型和竞技场实测运行在本机 CPU。风险页交互覆盖本机服务的模型缺失降级。缺失证据的 Unicode 字符范围、导航和空态另以模拟规则响应检验。已有建议采纳通过旧库与 API 测试验证，本批范围为已有建议的处理流程。
- 在隔离副本上执行 `backend.database.migrate`，将含原件及审查记录的 `0004` 升至 `0007` 并再次运行，核对原件字节、审查立场、合同类型及外键。`tests/test_review_risks.py` 验证 `0006` 数据回填和已有采纳，工作流用例验证旧待融合记录恢复、既有终态保留以及后续任务继续处理。迁移日志为 `storage/tests/04/final-3b7d74c/migration.log`。
- 复用 `storage/experiments/batch03-recovery-01/` 和语料版本 `zh-contracts-v2`。锁、测试、验证与条款模型 JSON 的 SHA-256 均与第三批交接一致。第三批独立条款召回率 77.27% 由实验中心读取已有测试报告。桌面与 API 测试重载本机权重，模型开发与训练均属于第三批。此次没有付费外发。

### 归档

本地验收先记录于 `e34177a`。2026 年 12 月 16 日按依赖顺序发表验收记录，回读确认 #11、#12、#13、#18 均已关闭，父任务 #1 仍开放。代码和测试产物留在本地。[#11 验收留言](https://github.com/64922/contract-risk-analyzer/issues/11#issuecomment-7741255677) · [#12 验收留言](https://github.com/64922/contract-risk-analyzer/issues/12#issuecomment-7741258928) · [#13 验收留言](https://github.com/64922/contract-risk-analyzer/issues/13#issuecomment-7741262859) · [#18 验收留言](https://github.com/64922/contract-risk-analyzer/issues/18#issuecomment-7741265550) · [父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1)

五个本轮临时工作树均已合入且无未提交文件，经核对后解除关联并移除。各分支、主仓库和 `storage/tests/04/` 验收产物均保留。带注释的本地标签 `checkpoint-04` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-04^{commit}'` 核验。第 5 批等待用户另行指令。

## 第五批交接

2026 年 12 月 16 日在 `codex/integration` 完成第 5 批本地验收。起点 `a2ed09e5b4f8d135b45146d81eab55a32c8818de` 对应 `checkpoint-04`，技术验收提交为 `2e74e3caf6d1338c9fcdc7ad7f2284b31d9aad1e`。依赖提交 `1604082` 统一安装 `faiss-cpu==1.16.1`、`rank-bm25==0.2.2`、`jieba==0.42.1`、`langgraph==1.3.3`。GitHub 原生依赖已核对：#4 无阻塞，#20 前置 #7/#14、#15 前置 #4/#7/#12/#14、#17 前置 #4/#11/#14、#16 前置 #13/#15 均已满足。实际按 #4 与 #20 并行、#4 合入后 #15、#15 合入后 #16、再 #17 顺序在本地调度（#15/#16/#17 共享迁移链与前端阅读器，串行避免冲突）。

| Issue | 实现提交 | 合并提交 | 交付行为 |
| --- | --- | --- | --- |
| #4 | `52ee82b` | `8bdca60` | 三类真实知识来源共 111 条（法规 70、示范条款 16、业务规则 25），BM25、BGE+FAISS、RRF 三种检索与 V2 知识库页接入，来源回查及索引/来源失效反馈。 |
| #20 | `1b92f45` | `6b721f7` | 设置持久化、实际 GPU/CUDA/模型/磁盘/记录状态、安全连接测试与增强默认开关；凭据与预算不暴露，切换不改历史任务。 |
| #15 | `09a4eff` | `978d761` | LangGraph 编排风险审查与依据核验智能体，白名单工具与限次限时，结构化/原文/引用校验，证据不足待复核、降级保留本地规则结果、`0008_review_agents` 迁移与进度图/核验展示。 |
| #16 | `77e591b`、`cd19b74` | `aae6565`、`cd19b74` | 按需条款修订智能体（LangGraph），结合立场、原文、核验与范本，展示差异/原因/影响/依据及无充分依据提示，采纳/忽略/恢复仅当前任务，`0009_review_revisions` 迁移。 |
| #17 | `1c93308` | `c634b56` | 任务内合同问答（快捷/自由提问）、SSE 流式、取消、引用定位与知识来源回查、历史持久化与相似合同隔离，云端关闭/失败/证据不足说明限制，`0010_contract_qa` 迁移与 V2 AI 问答页。 |

### 审查和验收

- 对 `checkpoint-04...c634b56` 执行 `code-review` 双轴审查。工程规范轴发现测试文件超 500 行、BGE 进程内加载未标记、问答取消竞态/异常误记取消、跨层私有导入及重复/未使用参数/前端链接校验/文档矛盾；Spec 轴发现语义审查未读取本地规则/要素结果、条款修订未将核验与范本纳入模型输入且未经 LangGraph、核验/修订/问答未核对适用条件、仓库来源与查询集换行字节与正式清单/文档不一致、测试首行乱码。修复提交 `dbebf0b`（12 个提交，含来源与规则快照原始字节固定、统一检索器加载并标记 BGE、问答终态原子更新与异常安全失败、公共 `evidence` 适用条件/引用校验、语义白名单读取本地规则/要素上下文、修订真实 LangGraph 图与脱敏核验/范本上下文、共享云调用/错误/敏感值/检索辅助、前端安全 URL 校验、拆分测试与文档同步）经 `2e74e3c` 合入。复核未发现阻塞项或残留越界。
- Python 3.11.18 `contract-risk` 环境设置 `PYTHONUTF8=1`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`CUDA_VISIBLE_DEVICES=-1`、`CONTRACT_RISK_TEST_ARTIFACTS=D:/contract-risk-analyzer/storage`，运行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/05/final/run/pytest -q`：**263 passed**，532.84 秒，1 条既有 jieba `pkg_resources` 弃用提示；日志 `storage/tests/05/final/run/pytest.log`。`python -m pip check` 通过；`git -c core.whitespace=cr-at-eol diff --check checkpoint-04...HEAD` 与 `git diff --exit-code baseline-v2 -- docs/ui-v2` 均通过（日志同目录）。
- pnpm 11.25.0 下 `corepack pnpm --dir frontend run typecheck`、`corepack pnpm --dir frontend run build` 通过（既有 Vite 依赖指令与分块体积提示），日志 `typecheck.log`、`build.log`。`python frontend/preview.py` 通过全部 12 个 V2 视图及三档布局检查（`preview.log`）。
- Edge 桌面回归全部通过：`desktop_import.py`、`desktop_parsing.py`、`desktop_archive.py`、`desktop_extraction.py`、`desktop_lab.py`、`desktop_risks.py`、`desktop_settings.py`、`desktop_library.py`、`desktop_agents.py`、`desktop_revisions.py`、`desktop_qa.py`。使用隔离 `--test-root D:/contract-risk-analyzer/storage/tests/05/final/run/desktop`，涉及模型/知识库/智能体的脚本另传 `--artifact-root D:/contract-risk-analyzer/storage`；各日志与产物目录位于 `storage/tests/05/final/run/`。覆盖设置、知识检索、多智能体降级与核验、按需修订采纳闭环、问答流式/取消/引用定位/重启，以及 1280×720、1366×768、1920×1080 三档布局。
- 数据库迁移：以 `storage/tests/04/migration/fixture-0004.sqlite3` 隔离副本执行 `backend.database.migrate` 两次，由 `0004_review_workflow` 升级至单一 head `0010_contract_qa`，核对原件字节、审查、工作流记录保留，新增 `review_agent_runs`、`review_revisions`、`review_qa_messages` 等表，`integrity_check=ok` 且外键检查为空；日志 `storage/tests/05/final/run/migration.log`。单元测试同时覆盖各阶段旧库升级与删除级联。
- 复用第三批锁定模型 `storage/experiments/batch03-recovery-01/` 与语料版本 `zh-contracts-v2`，未重新训练、未运行 GPU 训练或评测；测试仅 CPU。未写入演示库、未发起真实付费调用（费用 0 元）。所有云端调用以 `httpx.MockTransport` 或无密钥零外发路径验证，未执行真实 DeepSeek 调用。

### 知识与运行产物

- 知识版本 `zh-contract-knowledge-v1` 位于 `storage/knowledge/zh-contract-knowledge-v1/`，索引位于 `storage/indexes/zh-contract-knowledge-v1/`，共 111 条、10 个来源；`items.json` SHA-256 `1d8a9793f9e5aa9f17c69fb2108630a2ce60f731bbea6087ffefabf5e9674c93`、`manifest.json` `f20e72a781dbf894e15b78722744fee9321626b4b14239330312f2efb0e637e0`、`evaluation.json` `c64189fdead6fe24956a8560e6558d49cea12641f15c3fa4ec9cbef0ddd6549f`、`bm25.json` `814641ea747503ca7d7faf58a2ae9085b3957b14ea209bbec4970458e7eb5767`、`vectors.faiss` `65fa520bad86bbe1737dd22d46a51123739147c431439d4f79f157e41c12e68d`、索引 `manifest.json` `d76c98534b092a688a68200bb483ed6c70058bef9a5ad62f98374f4bafc15f75`。查询集 `knowledge_eval/queries.json` SHA-256 `40a39b2a6ad80cb82dc86dba5c72077073e2a911e0e0f5177c43b7806a89de6d`，仓库来源/规则/查询集原始字节已由 `.gitattributes` 固定并与正式清单一致。
- 39 条固定查询实测（CPU）：BM25 Recall@5 98.72%、MRR 96.15%；BGE+FAISS Recall@5 96.58%、MRR 95.73%；RRF 混合 Recall@5 98.72%、MRR 97.44%。最终验收执行 `contract_knowledge verify` 通过，并独立重跑 `evaluate`（`storage/tests/05/final/run/evaluation-recheck.json`）复核；日志 `knowledge-verify.log`、`knowledge-evaluate.log`。隔离重建 `storage/tests/05/review-fix/rebuild-final/` 的 `items.json`、`bm25.json`、`vectors.faiss` 与正式版本逐字节一致，评测结果/逐查询排序/查询集摘要一致（清单差异仅构建时间、耗时与隔离模型目录绝对路径）。指标基于小型策展知识库与单次标注查询集，不代表开放域法律检索效果。
- BGE 中文向量模型固定本地缓存 `storage/cache/bge-small-zh-v1.5/8399f11f8da998fe932df2684586c92024219d05`（ModelScope `BAAI/bge-small-zh-v1.5`，config/model/tokenizer 摘要与 `docs/knowledge-base.md` 一致）。设置持久化在运行库同目录 `settings.json`（生产为 `storage/runtime/settings.json`），未改 schema 或演示库。

### 真实与模拟边界及限制

- 智能体语义审查、依据核验、条款修订与合同问答的真实 DeepSeek 调用未实测（无密钥、零付费）。启用前须按 `docs/deepseek-cloud.md` 与 `docs/system-settings.md` 核对官方计价、配置 `DEEPSEEK_API_KEY` 与有效期内 `DEEPSEEK_PRICING_VERIFIED_AT`，并在用户授权后人工发起。共享脱敏词汇边界导致含生僻词/自由表述的片段降级为 `unsafe_fragments`；云模型单次输出上限 256 token、修订最多一次调用、问答每次最多 3 个片段 600 字；缺失条款风险不支持自动生成修订草案；语义/修订/问答结果为待复核线索，不构成法律意见。
- 已知限制：知识库为小型策展集合且查询集由开发助手一次性冻结、未做多人一致性校验；依据核验为本地确定性回查与适用条件规则核对，不做法律推理；模型加载状态为进程级；无真实云端质量与时延数据。

### 归档

本地验收先记录于 `f34e183`。2026 年 12 月 16 日按依赖顺序发表验收记录并回读状态：#4、#20、#15、#16、#17 均已关闭，父任务 #1 仍开放。代码、分支、标签和测试产物留在本地，未推送。[#4 验收留言](https://github.com/64922/contract-risk-analyzer/issues/4#issuecomment-7755754637) · [#20 验收留言](https://github.com/64922/contract-risk-analyzer/issues/20#issuecomment-7755756219) · [#15 验收留言](https://github.com/64922/contract-risk-analyzer/issues/15#issuecomment-7755757633) · [#16 验收留言](https://github.com/64922/contract-risk-analyzer/issues/16#issuecomment-7755759070) · [#17 验收留言](https://github.com/64922/contract-risk-analyzer/issues/17#issuecomment-7755760412) · [父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1)

六个本轮临时工作树（`codex/issue-4`、`codex/issue-20`、`codex/issue-15`、`codex/issue-16`、`codex/issue-17`、`codex/batch-05-review`）的提交均已在集成历史中，工作树干净，经核对后解除关联并移除；各分支、主仓库和 `storage/tests/05/` 验收产物均保留。带注释的本地标签 `checkpoint-05` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-05^{commit}'` 核验。第 6 批等待用户另行指令；启动时先核对本批交接、`checkpoint-05` 与 GitHub 原生依赖（#19 待 #16、#21 待 #6/#17/#18/#19/#20），不越批执行。

## 第六批交接

2026 年 12 月 16 日在 `codex/integration` 完成第 6 批本地验收。起点 `e61404c11698dcec78d31766998bb8ca7ff28f45` 对应 `checkpoint-05`，技术验收提交为 `4df0b387b6d0f20b33cf102ca1130191ccece705`。GitHub 原生依赖已核对：#16、#6、#17、#18、#20 均已关闭；#19 先由独立工作树验收合入，#21 随后按规范在本地调度并验收。全史审查起点沿用 `533dc4a5c4f095cbe16d038a27e561d310552ff1`，`baseline-v2` 剥离提交为 `ec7bfbb903d3a5fdb31c57710dd5f929675d1b8a`。

| Issue | 实现提交 | 合并提交 | 交付行为 |
| --- | --- | --- | --- |
| #19 | `16d2973ee12f14ecbaad1dfa21549928f1450577` | `05c0e31fdf0127aca3f14fc8f139998c9d9f5b5c` | 已保存审查的专业 A4 报告：摘要、要素表、逐项风险页、动态分页、模拟采纳内容与打印；分离渲染在线与离线快照兼容。 |
| #21 | `2339203`、`55662b4`、`9d96c98`、`0183c744706e010d1b7d43636c33876efe484973` | `4c6543743cc5bc7946162e0dbc53fccbc3ad6603` | 真实首页仿真示例、公开合同节选三格式、启动脚本、交付报告与 33 项规格映射；冻结风险样本与业务评测。 |

### 双轴审查与修复

- 对 `checkpoint-05...4c65437` 的完整差异及 `533dc4a...4c65437` 做了独立双轴审查，发现 6 项问题及交付边界说明；修复提交 `bd576a1c63e7ced2d41f5dba85ef0f1d7595c0f8` 经独立合并提交 `4df0b38` 合入，复审无阻塞项。
- 报告覆盖：快照同时保留本地规则覆盖与云端增强覆盖，报告分别显示本地规则与云端增强状态并兼容无新字段的旧快照；云端增强失败（规则仍完整）与无模型（规则部分覆盖）用例均断言文案。
- 长金额分页：关键条款表将超长规范化金额移入可分页的第三列并缩短固定位置列。Edge 以 4800 位数字金额验证实际 A4 PDF 首尾、规范化值、12 页上限、打印表格不越过页脚及三档布局。
- 冻结 V2 交互：`frontend/preview.py` 对正式构建检查知识库/竞技场本机服务离线反馈，另在三档尺寸打开冻结 `docs/ui-v2/review.html` 独立核对关键词 1 条、向量 3 条与竞技场「仅显示差异」；`docs/ui-v2` 与 `baseline-v2` 无差异，正式真实服务回归 `desktop_library.py`、`desktop_lab.py` 保留。
- Unicode 长度：确认页主体与可选业务角色统一按 Unicode 码点限 60，与服务端 `StringConstraints(max_length=60)` 一致；`𠮷`×58＋2 字用例覆盖上传、确认、档案重开与报告，并验证可正确截断超长输入。
- 云端问答：自由文本统一标为 `pending_review`、`review_required=true`，附「已定位引用的合同原文。请据引文复核模型结论」；旧 `completed+cloud+sufficient` 记录读出时转换并保留正文、引用与本地检索状态。SSE、持久化、刷新、重启、旧存档兼容与 Edge 展示已回归，未改数据库 schema 或生产锁。
- 导入与边界文档：无模型时导出报告由禁用改为可进入并显示「本地规则部分覆盖」「本地模型不可用」；首页示例改为真实上传确认，验证仿真标记与过期响应保护。README 与交付报告明确新机需另行取得原锁及产物，重训权重仅用于独立离线运行，生产锁不会自动替换；构建体积按修复后实际值更新为 JS 1,209.06 kB（gzip 407.49 kB）。

### 验收证据

- Python 3.11.18 `contract-risk` 环境设置 `PYTHONUTF8=1`、`HF_HUB_OFFLINE=1`、`TRANSFORMERS_OFFLINE=1`、`CUDA_VISIBLE_DEVICES=-1`、`CONTRACT_RISK_TEST_ARTIFACTS=D:/contract-risk-analyzer/storage` 并清空云端凭据，运行 `python -m pytest -p no:cacheprovider --basetemp D:/contract-risk-analyzer/storage/tests/06/final-4df0b38/pytest-tmp -q`：**264 passed**，1 条既有 jieba 弃用提示，耗时 656.44 秒；日志 `storage/tests/06/final-4df0b38/pytest.log`。`python -m pip check` 通过，日志同目录 `pip-check.log`；仓库未配置独立 precheck 或 lint。
- `corepack pnpm --dir frontend run typecheck`、`run build` 通过，日志 `storage/tests/06/final-4df0b38/typecheck.log`、`build.log`；生产 JS 1,209.06 kB（gzip 407.49 kB），CSS 46.89 kB（gzip 11.24 kB），保留既有 Vite 依赖指令与分块体积提示。
- `python frontend/preview.py` 通过正式构建 12 个视图及三档尺寸，并通过冻结 V2 知识库/竞技场三档交互检查；日志 `preview.log`。
- 受影响 Edge 串行重跑均通过：`desktop_import.py`、`desktop_archive.py`、`desktop_report.py`、`desktop_delivery.py`、`desktop_qa.py`；日志与产物位于 `storage/tests/06/final-4df0b38/desktop/`（目录 `desktop-esxvfvcu`、`desktop-archive-oj1meetc`、`desktop-report-sinfpvnx`、`desktop-delivery-9u_3pppk`、`desktop-qa-shh0fri7`）。`desktop_report` 与 `desktop_delivery` 复验原件字节/哈希一致、A4 尺寸、长金额 PDF、采用与降级路径。其余未受本次修复直接影响的 Edge（`desktop_parsing`、`desktop_extraction`、`desktop_lab`、`desktop_risks`、`desktop_settings`、`desktop_library`、`desktop_agents`、`desktop_revisions`）沿用 `storage/tests/06/integration-4c65437/` 在 `4c65437` 的通过证据，其中 `desktop_library`/`desktop_lab` 的真实入口未改动；修复工作树定向日志保留在 `storage/tests/06/review-fix/`（含 `qa-suite.log` 20 passed、`qa-fixed.log`、`report-fixed2.log`、`import-fixed.log`、`preview-verify.log`）。
- 冻结归档与空白检查：`git diff --exit-code baseline-v2 -- docs/ui-v2` 退出码 0；`git -c core.whitespace=cr-at-eol diff --check checkpoint-05...HEAD` 与 `533dc4a5c4f095cbe16d038a27e561d310552ff1...HEAD` 均退出码 0，记录于 `storage/tests/06/final-4df0b38/final-checks.log`。本批无新增 migration，沿用隔离升级证据 `storage/tests/06/migration-85095940/migration.log`（`0004_review_workflow` 与空库升到 `0010_contract_qa` 并重复迁移，原件 SHA-256、立场、任务、完整性和外键通过）。

### 产物、真实与模拟边界及限制

- 复用第三批锁定模型 `storage/experiments/batch03-recovery-01/`（锁 `508b4a54f834900772ab43b43d91bff045a1d31d3815867453b2f8d383c86ce6`）、语料 `zh-contracts-v2` 与知识版本 `zh-contract-knowledge-v1`；未重新训练、未替换生产锁、未运行 GPU 训练或评测。隔离复算 `storage/tests/06/model-recheck-64674807/` 使用 `522f117` 评估源码与复制产物：关键条款 408/528＝77.27% 达 65% 底线，四组实体与合同类型/类别分组与原历史一致；知识库 39 条固定查询逐项与汇总相同，RRF Recall@5 98.72%、MRR 97.44%。
- #19 工作树与集成验收证据：`storage/tests/06/issue-19/desktop-report-bor3_8pi/`（实际 33 页长报告与 9 页模拟采纳报告、三档截图）和 `storage/tests/06/merge-19/`；合入后 typecheck、build、preview 12 视图与完整报告回归通过。
- #21 证据：`storage/tests/06/issue-21/delivery.log`、`desktop-delivery-k3tuudqg/`（3 份官方示范文本节选输出 PDF/DOCX/TXT，3 份独立仿真风险材料与 3 个首页仿真示例，取消、隔离、报告、脱敏失败降级；无私人签署合同）、`launcher.log` 与 `route-green.log`（start.ps1 返回 HTTP 200、隔离建库、裸哈希不进入仿真页）、`v2/`（12 视图 × 3 分辨率截图）。交付说明与 33 项规格映射见 [交付报告](../delivery.md) 与 [README](../../README.md)。
- 真实本地链路实测：解析、真实本机模型推理、规则、RAG、多智能体降级、问答本机检索/取消/重启、报告 A4 PDF 与 `start.ps1` 启动；硬件打印未实测，验收以 Edge 生成 A4 PDF 为准。付费云端语义、修订、问答生成未实测，全部使用 TestClient / MockTransport 验证，真实 DeepSeek 调用 0 次、费用 0 元；脱敏限制、计价未核验、无密钥与输出校验均按真实与模拟边界披露。
- 风险 F1 是 75% 努力目标：3 份固定仿真样本上本次实测 TP 4、FP 0、FN 4，精确率 100%、召回率 50%、Micro-F1 66.67%；样本由开发助手标注、人工复核 0，未用金标调规则或更换样本，照实披露。NLP 训练参数、CPU 时延与显存数据见交付报告，未重新训练。

### 归档状态

2026 年 12 月 16 日在 GitHub 按依赖顺序发表验收记录并回读状态：[#19 验收留言](https://github.com/64922/contract-risk-analyzer/issues/19#issuecomment-7758556608)、[#21 验收留言](https://github.com/64922/contract-risk-analyzer/issues/21#issuecomment-7758558053)，#19、#21 均已关闭，[父任务 #1](https://github.com/64922/contract-risk-analyzer/issues/1) 保持开放。代码、分支和标签仅在本地，未推送、未开 PR、未合并 `main`。

三个本轮临时工作树（`codex/issue-19`、`codex/issue-21`、`codex/batch-06-review`）的提交均已在集成历史中，工作树干净、无运行中测试进程并已移除；各分支保留，主仓库和 `storage/tests/06/` 验收产物均保留。带注释的本地标签 `checkpoint-06` 指向包含本记录的归档提交，以 `git rev-parse 'checkpoint-06^{commit}'` 核验。

## 后续

六轮分批开发已完成全部本地技术验收。等待用户决定是否合并到 `main` 与发布；本轮未推送、未开 PR、未合并 `main`。若继续维护，先核对本批交接、`checkpoint-06` 与 GitHub 状态，保留冻结 `docs/ui-v2` 和本地产物边界。
