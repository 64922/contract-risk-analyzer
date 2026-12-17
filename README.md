# 契衡

面向中小微企业的中文合同本机审查工作台。上传文本型 PDF、DOCX 或 TXT，在本机完成条款要素抽取、关键条款识别、规则与语义风险审查、依据回查、按需修改建议和 A4 审查报告；仅在用户开启时经受控脱敏调用 DeepSeek 增强。

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[页面验收清单](docs/ui-review.md) · [可交互原型（V2 示例数据）](docs/ui-v2/review.html) · [交付验收报告](docs/delivery.md) · [规格说明](docs/spec.md)

<p>
  <img src="docs/ui-v2/home-1366.png" width="49%" alt="契衡工作台首页：可选择或拖放文本型 PDF、DOCX、TXT，或点击买卖、服务、租赁三类仿真示例；右上角标注本机原型、示例数据、模型未连接">
  <img src="docs/ui-v2/reader-1366.png" width="49%" alt="契衡合同审查工作台：左侧合同目录、中间原文预览与高亮、右侧风险清单和综合风险指数；右上角标注本机原型、示例数据、模型未连接">
</p>

> 图为 V2 定稿原型快照（界面为示例数据，模型未连接）；12 个视图的定稿快照见 [docs/ui-v2](docs/ui-v2/)。
>
> 本项目是一人、约一周的大学 NLP 课程设计，已按 [Spec #1](docs/spec.md) 完成六批交付。系统输出用于定位待核对事项，签约判断仍由审查人作出，不构成法律意见。

<details>
<summary>目录</summary>

- [是什么](#是什么)
- [快速开始](#快速开始)
- [本机模型与知识产物](#本机模型与知识产物)
- [实测结果与已知限制](#实测结果与已知限制)
- [验证与复现](#验证与复现)
- [技术栈与架构](#技术栈与架构)
- [文档索引](#文档索引)
- [贡献](#贡献)
- [许可证](#许可证)

</details>

## 是什么

中小微企业在签约前需要确认谁在什么条件下履行哪些义务，以及哪些约定值得优先协商。缺少专职法务时，逐页核对金额、期限、违约责任和保密义务耗时，也容易遗漏缺失条款或混淆双方立场；只给风险分数或一段摘要，审查人仍难以核对原文和跟进处理。

契衡在本机完成一次可追溯的中文合同审查：

- **文件接入与定位**：支持文本型 PDF、DOCX、TXT，保留章节、页码与段落锚点；提供文档结构校验、PDF 原件预览及 DOCX、TXT 原件下载，可在确认页修正合同类型、签约主体和审查立场（甲方、乙方或中立）。
- **本地 NLP**：BIO 序列标注抽取主体、金额、日期、期限、比例、标的、地点七类条款要素；条款多标签识别覆盖付款、履行、验收、违约责任、保密、解除、争议解决，允许同一段落识别为多类。
- **本地规则审查**：25 条可追踪规则覆盖买卖、服务、租赁专项与通用检查，输出等级、涉及主体、触发原因、证据和来源；综合风险指数按高 32 分、中 16 分、低 6 分汇总，最高 100 分，用于安排复核优先级。
- **受控云端增强（默认关闭）**：开启后由 LangGraph 编排语义风险审查与依据核验；无密钥、计价未核验、脱敏失败、预算不足、超时或调用失败时明确跳过或标示未完成检查，并保留本地规则结果。详见[受控多智能体审查与依据核验](docs/agents-workflow.md)。
- **按需条款修订**：点击风险「修改建议」时，结合审查立场、精确原文片段、核验结果与本地检索的示范条款生成结构化草案，展示原文差异、原因、影响与依据充分/无充分依据提示；采纳、忽略与恢复只写入当前任务，不改写原件。详见[按需条款修订智能体与修改建议](docs/revision-agent.md)。
- **合同智能问答**：围绕当前审查任务提问，SSE 流式显示，生成中可取消，任务内历史持久化并在重启后恢复；合同引用可定位并高亮原文段落，知识引用可回查来源；模型引用经服务端锚点与来源校验，不合法引用会被丢弃或标为待复核。详见[合同智能问答与引用定位](docs/contract-qa.md)。
- **知识库与检索**：111 条知识（法律法规 70 条、示范条款 16 条、审查规则 25 条），支持按分类与合同类型过滤，并比较 BM25 关键词、BGE 向量与 RRF 混合检索，可回查官方来源。详见[法律知识库与 RAG 混合检索](docs/knowledge-base.md)。
- **档案、报告与设置**：合同档案支持筛选、排序、重开、换立场重新审查及确认删除，删除一条记录不影响其他记录访问共同引用的原件；A4 报告汇集要素、关键条款、可追溯风险和已采纳修改建议，可分页预览、缩放并通过浏览器打印或另存为 PDF；系统设置页展示实际 GPU/CUDA、本地模型锁定与加载、磁盘和本机记录状态，并持久化默认云端增强开关（默认关闭，保存于 `storage/runtime/settings.json`）。详见[系统设置与运行状态](docs/system-settings.md)。
- **实验与复现视图**：NLP 实验中心、数据集分析与模型竞技场（同一文本并排运行四组抽取方法并只看差异），详见[统一实体与关键条款离线评估](docs/nlp-evaluation.md)。

## 快速开始

### 日常启动

在仓库根目录打开 PowerShell。已完成安装并保存 DeepSeek 密钥后，每次只需运行一条命令。

```powershell
.\deepseek.ps1
```

待服务启动后打开 [契衡工作台](http://127.0.0.1:8765/)。保持终端开启，按 `Ctrl+C` 停止服务。两种启动脚本默认都使用 8765 端口，切换前先停止旧服务。

| 场景 | PowerShell 命令 |
|---|---|
| 首次使用或通过剪贴板更换密钥 | `.\deepseek.ps1 -FromClipboard` |
| 使用已保存的密钥，首次使用时可隐藏输入 | `.\deepseek.ps1` |
| 重新隐藏输入密钥 | `.\deepseek.ps1 -ResetKey` |
| 不加载脚本保存的密钥 | `.\start.ps1` |

### 首次安装

准备 Windows、PowerShell、Conda、Node.js 和 pnpm。验收环境使用 Python 3.11、Node.js 24 和 pnpm 11，详见[交付验收报告](docs/delivery.md)。以下命令在仓库根目录执行。已有 `contract-risk` 环境时跳过第一行，已安装 pnpm 时可将 `corepack pnpm` 替换为 `pnpm`。

```powershell
conda env create -f environment.yml
conda activate contract-risk
python -m pip install -r requirements.txt
corepack pnpm --dir frontend install --frozen-lockfile
corepack pnpm --dir frontend run build
```

构建完成后选择一种方式启动。仅使用本地审查时，运行 `.\start.ps1` 并在合同确认页关闭「云端增强分析」，无需密钥。使用 DeepSeek 时继续下一节。

### 首次配置 DeepSeek

1. 在 [DeepSeek 开放平台](https://platform.deepseek.com/api_keys) 创建密钥。在项目根目录运行 `.\deepseek.ps1 -FromClipboard`。
2. **等终端出现提示后再复制完整密钥**，回到终端直接按回车，无需粘贴。此选项会读取剪贴板，配置成功后会替换已保存的密钥。用完请清除剪贴板及其历史记录。
3. 对照[官方计价](https://api-docs.deepseek.com/zh-cn/quick_start/pricing/)核对脚本显示的模型和费率。仅在一致时输入 `Y`，脚本将保存配置并启动服务。核验有效期为 24 小时，过期后需重启并再次核验，无需重新输入密钥。
4. 打开「设置 → 云端与隐私」，开启「默认启用云端增强」，点击「检查 DeepSeek 连接」。真实连接测试可能产生少量费用。新任务在确认页核对「云端增强分析」，历史任务需选择「重新审查」才能更改开关。

脚本使用当前 Windows 账户加密保存密钥，配置文件位于 `%LOCALAPPDATA%\Qiheng\deepseek.xml`。删除该文件可清除本机保存的配置。脚本启动期间自动设置 `DEEPSEEK_API_KEY` 和 `DEEPSEEK_PRICING_VERIFIED_AT`，退出后恢复原值。请勿提交密钥或配置文件。详见 [DeepSeek 安全调用](docs/deepseek-cloud.md)。

### 构建与自定义启动

`deepseek.ps1` 优先使用 `$HOME\anaconda3\envs\contract-risk\python.exe`，找不到时使用当前终端的 `python`。如果 Conda 安装在其他位置，请先执行 `conda activate contract-risk`。修改前端后，在启动前重新执行 `corepack pnpm --dir frontend run build`。

`start.ps1 -Build` 可一次完成前端构建和服务启动。`start.ps1` 支持 `-StorageRoot`（默认 `storage`）、`-ArtifactRoot`（独立模型产物目录）和 `-Port`（默认 8765）。也可直接调用后端入口。

```powershell
python -m backend --storage-root <存储根绝对路径> [--artifact-root <产物根绝对路径>] [--port 8765] [--api-only]
```

### 预期结果

- 终端正常启动后，打开本机工作台 <http://127.0.0.1:8765/> 进入工作台首页；服务只监听 IPv4 回环地址。独立离线定稿预览可在浏览器打开 `docs/ui-v2/review.html`（V2 定稿原型，使用独立示例数据）。
- 首页可拖放或选择[演示合同](演示合同/)中的三份 TXT 文件，或点击买卖、服务、租赁三类仿真示例：示例使用 V2 正文生成带「仿真示例」标记的 UTF-8 TXT，走同一套上传、确认、审查、档案和报告流程。
- 在确认页核对或修正合同类型与签约主体，选择审查立场后启动；进度页显示真实节点状态、输出和耗时，断线或刷新后可恢复。
- 仅安装基础依赖、尚无本机模型与知识索引产物时，仍可完成解析和本地规则降级审查；完整要素抽取、关键条款和 BGE 向量检索需要下节的本机产物。

### 文件与存储说明

- 中文 TXT 支持 UTF-8（可含 BOM）和 GB18030，单份最多 1 MiB；文本型 PDF 和 DOCX 单份最多 8 MiB，PDF 最多 200 页。扫描件需先转换为带文本层的 PDF，加密文件需先解密；缺少签约主体时可在确认页补录。
- 启动时 Alembic 自动将 SQLite 数据库升级到当前版本，路径为 `storage/runtime/contracts.sqlite3`。上传草稿仅在服务进程内暂存，超时、超出暂存上限或重启后需要重新上传；确认后，原文件、正文和确认记录持久化保存。重启时沿用同一个存储根目录；使用 Git 工作树时，用 `-StorageRoot` 指向主仓库 `storage` 的绝对路径。
- 切换云端增强开关不改写历史任务；连接测试沿用云端安全调用边界，不展示凭据或预算（见[系统设置与运行状态](docs/system-settings.md)）。

### 前端开发模式

在仓库根目录将 `$contractStorage` 设为存储绝对路径，分别在两个终端启动后端 API 与 Vite 开发服务：

```powershell
$contractStorage = [IO.Path]::GetFullPath((Join-Path (Get-Location) 'storage'))
python -m backend --storage-root $contractStorage --api-only
```

```powershell
corepack pnpm --dir frontend dev
```

访问 Vite 输出的本机地址，API 请求代理到回环地址的 8765 端口。

## 本机模型与知识产物

完整本地要素抽取、关键条款和 BGE 向量检索使用本机权重、实验锁与知识索引。这些产物位于 `storage/` 下，不提交 Git，新克隆的仓库需要从原验收环境取得，或按训练与构建文档重新生成；缺少产物时系统保留可执行规则并显示覆盖限制。

在已激活的 `contract-risk` 环境安装与验收记录一致的依赖。下方 PyTorch 命令对应实测的 Windows CUDA 12.8 环境；载入正式在线权重时应用使用 CPU。

```powershell
python -m pip install torch==2.11.0+cu128 --index-url https://download.pytorch.org/whl/cu128
python -m pip install transformers==4.57.6 scikit-learn==1.8.0 safetensors==0.7.0 numpy==2.4.6 scipy==1.17.1 tokenizers==0.22.2
```

- 正式在线模型从 `storage/experiments/batch03-recovery-01` 读取锁和条款模型，并根据锁读取 `storage/models` 和 `storage/cache` 中的权重及分词器。
- 向量检索从 `storage/knowledge/zh-contract-knowledge-v1`、`storage/indexes/zh-contract-knowledge-v1` 和 `storage/cache` 读取索引、清单与 BGE 权重。
- 新设备需另行取得原锁和相应产物，复制时保留相对层级。按训练文档新建的离线运行使用其独立的权重与锁，正式服务仍读取原验收锁。跨设备复现参照[离线评估](docs/nlp-evaluation.md)及[知识库构建校验](docs/knowledge-base.md)。
- 使用运行库和验收产物的独立路径时，通过 `-StorageRoot` 和 `-ArtifactRoot` 指定；`-ArtifactRoot` 使用与 `storage` 相同的相对目录布局（含 `experiments/`、`models/`、`knowledge/`、`indexes/`、`cache/`）。

## 实测结果与已知限制

以下数据来自[交付验收报告](docs/delivery.md)的隔离环境实测（Windows、Python 3.11.18、Node.js 24.15.0；在线模型推理和知识检索计时均使用 CPU）。条款与风险评测使用仿真/程序标注样本，真实人工和独立模型复核均为 0%；检索固定查询的标注由开发助手冻结，未做多人复核。

| 项目 | 样本 | 实测结果 | 目标或说明 |
| --- | --- | --- | --- |
| 关键条款识别（多标签） | 72 份仿真合同（买卖、服务、租赁各 24 份） | 微平均召回 77.27%（408/528），精确率 73.78%，F1 75.49% | 验收底线 65%，努力目标 80%，未达努力目标 |
| 条款要素抽取 | 同一金标段落，四组方法对比 | Micro-F1：规则基线 66.67%、BiLSTM-CRF 80.37%、MacBERT + Softmax 91.39%、MacBERT + CRF 88.89%；上线选中 MacBERT + Softmax | 努力目标 80% |
| 本地风险审查 | 3 份仿真合同（每类 1 份、每份 6 条约定），8 个金标风险，关闭云端增强 | 正确 4、多报 0、漏报 4；精确率 100%，召回率 50%，Micro-F1 66.67% | 努力目标 75%，未达；仅代表当前小样本 |
| 知识检索 | 111 条知识，39 条固定查询 | BM25 Recall@5 98.72% / MRR 96.15%；BGE + FAISS 96.58% / 95.73%；RRF 混合 98.72% / 97.44% | 固定查询与标注由开发助手冻结，未多人复核 |

已知限制：

- 关键条款识别中服务合同召回率为 57.14%，低于总体验收底线；租赁合同精确率 60.00%，误报较多。本地风险漏检为未确认交货地点、较长回款周期、缺失争议条款与间接表述的维修责任等，零误报只反映这 3 份材料。
- 真实 DeepSeek 调用的质量、时延、脱敏通过率与计价未实测；自动化与桌面测试中的云端调用均使用 `httpx.MockTransport` 模拟或无密钥零外发，费用为 0 元。
- 云端增强受共享脱敏边界约束：只允许有限合同词汇与标点，每次最多 3 个单行片段、总计 600 字，模型输出上限 256 token；含生僻词、自由表述或未识别专名的片段会被本机复验拦截，并可能整阶段降级为 `unsafe_fragments`。
- 缺失条款风险（`location.kind=missing`）没有可精确替换的原文片段，暂不支持自动生成修订草案；每个风险只保留最近一次修订尝试与最近采纳快照，不提供多版本草案历史或比较。
- 不支持扫描件与图片 OCR、旧版 DOC、在线编辑原件、自动改写 Word 和合同版本对比；不支持手机端适配、登录注册、团队协作、公网 SaaS、复杂权限及计费界面（见[规格范围外](docs/spec.md)）。
- 仅适配桌面端 1280×720、1366×768、1920×1080 三档视口，无登录注册页（见[页面验收清单](docs/ui-review.md)）。
- 法规与示范文本为固定快照（2026-12-14 或 2026-12-16 获取），法规可能修订，正式使用前应以官方最新发布文本为准；系统输出用于定位待核对事项，不构成法律意见（见[知识来源说明](knowledge_sources/README.md)）。

## 验证与复现

先按上文安装前端依赖。测试使用隔离 SQLite 数据库；Edge 回归覆盖三档桌面预览、非法输入后重选、进度恢复、三种格式的正文和原件，以及档案重开、重审与删除。在仓库根目录执行：

```powershell
python -m pip install -r requirements-dev.txt
$contractStorage = [IO.Path]::GetFullPath((Join-Path (Get-Location) 'storage'))
$env:CONTRACT_RISK_TEST_ARTIFACTS = $contractStorage
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUDA_VISIBLE_DEVICES = '-1'
$contractTests = Join-Path $contractStorage ('tests/local/' + [guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Force $contractTests | Out-Null
python -m pytest -p no:cacheprovider --basetemp (Join-Path $contractTests 'pytest-api')
corepack pnpm --dir frontend run typecheck
corepack pnpm --dir frontend run build
python frontend/preview.py
python tests/desktop_import.py --test-root $contractTests
python tests/desktop_parsing.py --test-root $contractTests
python tests/desktop_archive.py --test-root $contractTests
python tests/desktop_extraction.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_lab.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_risks.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_library.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_settings.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_agents.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_revisions.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_qa.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_report.py --test-root $contractTests --artifact-root $contractStorage
python tests/desktop_delivery.py --test-root $contractTests --artifact-root $contractStorage
```

预期结果：pytest 测试通过；前端类型检查与生产构建成功；`frontend/preview.py` 逐视图输出 `OK` 并在 `frontend/dist/` 生成三档截图；各 Edge 回归脚本完成。`frontend/preview.py` 与需要 `--artifact-root` 的回归脚本依赖 `storage` 中已有的本机模型与知识索引产物。

演示、训练与交付入口：

- 从首页打开三类仿真示例，核对合同类型和双方信息，确认后依次查看进度、原文证据、风险与报告。交付脚本会将三类[公开示范合同](knowledge_sources/contracts)节选转换为 PDF、DOCX、TXT，输出到隔离测试目录，可手工重复上传；独立风险评测另用[固定仿真样本](tests/delivery_cases.json)。
- 从[中文合同数据集构建与标注](docs/contract-corpus.md)开始构建和校验语料，再按[规则基线与 BiLSTM-CRF](docs/bilstm-experiment.md)、[统一实体与关键条款离线评估](docs/nlp-evaluation.md)复现实验。公开来源、划分、随机种子、模型版本和命令均在这些文档中。
- [交付验收报告](docs/delivery.md)记录业务路径、33 条规格对照、模型与风险实测、已知限制和本地回滚。

## 技术栈与架构

| 层 | 组件与版本 |
| --- | --- |
| 后端 | FastAPI 0.168.0、Pydantic 2.14.4、SQLAlchemy 2.0.59、Alembic 1.20.1、SQLite、Uvicorn 0.56.0、httpx 0.29.0、LangGraph 1.3.3 |
| 文档解析 | pdfplumber 0.11.8、python-docx 1.2.0；TXT 支持 UTF-8（含 BOM）与 GB18030 |
| 本地 NLP | PyTorch 2.11.0+cu128、Transformers 4.57.6、safetensors 0.7.0、tokenizers 0.22.2、NumPy 2.4.6、SciPy 1.17.1、scikit-learn 1.8.0；MacBERT、BiLSTM-CRF 与规则基线 |
| 检索 | jieba 0.42.1、rank-bm25 0.2.2、faiss-cpu 1.16.1、BGE-small-zh-v1.5、RRF |
| 前端 | React ^19.2.0、TypeScript ^5.9.0、Vite ^7.3.0、Tailwind CSS ^4.1.0、Radix Dialog ^1.1.0、Motion ^12.0.0、React Flow ^12.12.1、ECharts ^6.1.0（见 [frontend/package.json](frontend/package.json)） |
| 测试 | pytest 9.2.0、Playwright 1.66.0（本机 Edge） |

后端为 FastAPI 模块化单体，通过 REST 与 SSE 提供业务接口、工作流进度和问答流；SQLite、SQLAlchemy 和 Alembic 管理文档、条款、任务快照、要素、风险、修改建议、处理记录、问答与知识版本。前后端分离、训练与在线推理分离等设计取舍见 5 份架构决策记录（[docs/adr](docs/adr/)），领域术语见 [GLOSSARY.md](GLOSSARY.md)。

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [docs/spec.md](docs/spec.md) | 问题陈述、33 条用户故事、实现与测试决策、范围外 |
| [docs/delivery.md](docs/delivery.md) | 交付验收报告：业务路径、规格覆盖、实测指标、已知限制、回滚 |
| [docs/ui-review.md](docs/ui-review.md) | 12 个桌面视图定稿清单、源码位置与 V2 验收路径；[可交互原型](docs/ui-v2/review.html)、[A4 样张](docs/ui-v2/sample.pdf)、[源码快照](docs/ui-v2/source.zip) |
| [docs/agents-workflow.md](docs/agents-workflow.md) | 受控多智能体审查与依据核验：LangGraph 编排、工具白名单、结构化校验、降级与重试 |
| [docs/revision-agent.md](docs/revision-agent.md) | 按需条款修订智能体与修改建议：持久化、采纳/忽略/恢复、失败与降级 |
| [docs/contract-qa.md](docs/contract-qa.md) | 合同智能问答与引用定位：SSE、取消、引用校验、云端边界与降级 |
| [docs/knowledge-base.md](docs/knowledge-base.md) | 法律知识库与 RAG 混合检索：知识来源、构建、评测与限制 |
| [docs/system-settings.md](docs/system-settings.md) | 系统设置与运行状态：存储、状态字段、连接测试与安全边界 |
| [docs/deepseek-cloud.md](docs/deepseek-cloud.md) | DeepSeek 安全调用：脱敏白名单、计价核验、预算账本与故障处理 |
| [docs/risk-rules.md](docs/risk-rules.md) | 本地风险规则 v1：数值核对项、业务复核线、证据与覆盖 |
| [docs/contract-corpus.md](docs/contract-corpus.md) | 中文合同数据集构建与标注：复现版本、数据接口与标注口径 |
| [docs/bilstm-experiment.md](docs/bilstm-experiment.md) | 规则基线与 BiLSTM-CRF 实验 |
| [docs/nlp-evaluation.md](docs/nlp-evaluation.md) | 统一实体与关键条款离线评估：MacBERT 训练、模型选型与实测指标 |
| [docs/adr/](docs/adr/) | 5 份架构决策记录：抽取、数据、审查工作流、云端边界、本机部署 |
| [GLOSSARY.md](GLOSSARY.md) | 业务术语表：关键条款、条款要素、审查立场、风险点、综合风险指数等 |
| [knowledge_sources/README.md](knowledge_sources/README.md) | 知识来源快照、官方出处与使用条件 |
| [docs/implementation/](docs/implementation/) | 分批开发规范、批次与依赖、进度与交接（开发过程记录） |
| [docs/agents/](docs/agents/) | Issue 跟踪、分诊标签与领域文档约定 |

## 贡献

欢迎通过 GitHub Issues 反馈问题与建议，或提交 Pull Request。当前仓库未提供 `CONTRIBUTING.md`、变更日志或行为准则；分批开发规范与进度见 [docs/implementation](docs/implementation/)。请勿在 Issue 或提交中附上真实合同、密钥或凭据。

## 许可证

本项目采用 [MIT License](LICENSE)，Copyright (c) 2026 idiotGu。
