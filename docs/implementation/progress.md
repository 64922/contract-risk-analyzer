# 分批进度与会话交接

定稿标签 `baseline-v2` 对应 `ec7bfbb`。集成分支 `codex/integration` 从包含执行规范的 `main` 创建。后续以集成分支上本文件的最新记录为准。

## 新会话调用

在同一仓库开启新会话，发送以下内容，后续逐轮替换批次序号。

```text
$implement-spec
按仓库分批执行规范执行 Spec #1 的第二批。仅处理本批清单，完成审查、验收、交接和本地检查点后停止。
```

若本轮中断，明确指定“继续第 N 批”，先核对集成分支、已合并提交、GitHub 状态、工作树和持久化产物。若会话在另一台机器上且缺少本地开发分支或数据，先恢复相应成果，不能从 main 重做已验收工作。

## 状态表

| 批次 | GitHub Issue | 状态 | 预定标签 | 交接 |
| --- | --- | --- | --- | --- |
| 1 | #2、#3、#14 | 已验收 | `checkpoint-01` | [第一批交接](#第一批交接) |
| 2 | #5、#6、#7 | 已验收 | `checkpoint-02` | [第二批交接](#第二批交接) |
| 3 | #8、#9、#10 | 未开始 | `checkpoint-03` | — |
| 4 | #11、#12、#13、#18 | 未开始 | `checkpoint-04` | — |
| 5 | #4、#15、#16、#17、#20 | 未开始 | `checkpoint-05` | — |
| 6 | #19、#21 | 未开始 | `checkpoint-06` | — |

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
