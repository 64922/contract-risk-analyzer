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
| 2 | #5、#6、#7 | 未开始 | `checkpoint-02` | — |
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
