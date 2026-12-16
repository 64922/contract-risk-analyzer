# 契衡

契衡是面向中文合同的本机审查工作台。上传文本型 PDF、DOCX 或 TXT 后，可预览正文、确认合同类型和签约主体，并选择审查立场。审查工作台按章节、页码或段落定位正文，支持预览 PDF 原件及下载 DOCX、TXT 原件。

确认后，服务异步校验文档结构、本地抽取要素与规则审查，并在任务开启云端增强时经受控 LangGraph 编排语义风险审查、依据检索与依据核验；关闭或无密钥、超时、调用失败时明确跳过或标示未完成检查并保留本地规则结果。进度页显示真实节点状态、输出和耗时，断线或刷新后可恢复。风险工作台展示来源、核验状态与依据引用，详见 [受控多智能体审查与依据核验](docs/agents-workflow.md)。首页示例按钮使用带说明的 V2 演示流程。

条款修订智能体只在用户点击风险「修改建议」时按需调用，结合审查立场、精确原文片段、核验结果与本地检索的示范条款生成结构化草案，展示原文差异、原因、影响与依据充分/无充分依据提示；支持在当前任务内采纳、忽略与恢复待处理且不改写原件，生成草案、失败记录与采纳快照重启后可读取。详见 [按需条款修订智能体与修改建议](docs/revision-agent.md)。

审查工作台的「AI 问答」围绕当前审查任务的合同提问：支持快捷与自由提问、SSE 流式显示、生成中取消、任务内历史持久化与重启恢复；合同引用可定位并高亮原文段落，知识引用可回查来源。只检索当前任务文档与允许的公共知识库，模型引用经服务端锚点与来源校验，不合法引用会被丢弃或标为待复核；云端关闭时零外发并仅提供本机检索结果，失败、无密钥、计价未核验、脱敏失败或超时保留本机检索线索并说明限制。详见 [合同智能问答与引用定位](docs/contract-qa.md)。

合同档案支持筛选、排序、重开、换立场重新审查及确认删除。重新审查创建独立记录。删除一条记录后，其他记录仍可访问它们共同引用的原件。

知识库支持按法律法规、示范条款和审查规则分类及合同类型过滤，比较 BM25 关键词、BGE 向量与 RRF 混合检索并回查官方来源；版本、构建评测命令和实测结果见 [法律知识库与 RAG 混合检索](docs/knowledge-base.md)。

系统设置页展示实际 GPU/CUDA、本地模型锁定与加载、磁盘和本机记录状态，并持久化默认云端增强开关（默认关闭）。设置保存在 `storage/runtime/settings.json`，切换开关不改写历史任务；连接测试沿用云端安全调用边界，不展示凭据或预算。详见 [系统设置与运行状态](docs/system-settings.md)。

## 启动

在仓库根目录执行以下 PowerShell 命令。已有 `contract-risk` 环境时，从激活命令继续。前端使用 Node.js 与 pnpm。

```powershell
conda env create -f environment.yml
conda activate contract-risk
python -m pip install -r requirements.txt
pnpm --dir frontend install --frozen-lockfile
pnpm --dir frontend build
$contractStorage = [IO.Path]::GetFullPath((Join-Path (Get-Location) 'storage'))
python -m backend --storage-root $contractStorage
```

打开 [本机工作台](http://127.0.0.1:8765/)。服务只监听 IPv4 回环地址。启动时 Alembic 自动将 SQLite 数据库升级到当前版本，上传草稿仅在服务进程内暂存，超时、超出暂存上限或重启后需要重新上传。确认后，原文件、正文和确认记录保存在 `storage/runtime/contracts.sqlite3`。重启时沿用同一个存储根目录。使用 Git 工作树时，将参数指向主仓库的 `storage` 绝对路径。

中文 TXT 支持 UTF-8（可含 BOM）和 GB18030，单份最多 1 MiB。文本型 PDF 和 DOCX 单份最多 8 MiB，PDF 最多 200 页。扫描件需先转换为带文本层的 PDF，加密文件需先解密。可在工作台选择或拖放文件，缺少签约主体时可在确认页补录。此链路无需模型或云端密钥。

前端开发时，可在两个终端分别启动 `python -m backend --storage-root $contractStorage --api-only` 和 `pnpm --dir frontend dev`。访问 Vite 输出的本机地址，API 请求代理到回环地址的 8765 端口。

## 验证

先按上文安装前端依赖，在仓库根目录执行以下命令。测试使用隔离 SQLite 数据库。Edge 测试覆盖三档桌面预览、非法输入后重选、进度恢复、三种格式的正文和原件，以及档案重开、重审和删除。

```powershell
python -m pip install -r requirements-dev.txt
$contractTests = Join-Path $contractStorage ('tests/local/' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $contractTests | Out-Null
python -m pytest -p no:cacheprovider --basetemp (Join-Path $contractTests 'pytest-api')
pnpm --dir frontend run typecheck
pnpm --dir frontend build
python frontend/preview.py
python tests/desktop_import.py --test-root $contractTests
python tests/desktop_parsing.py --test-root $contractTests
python tests/desktop_archive.py --test-root $contractTests
python tests/desktop_settings.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_agents.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_revisions.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_qa.py --test-root $contractTests --artifact-root $contractStorage
```
