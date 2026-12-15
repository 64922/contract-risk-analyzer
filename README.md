# 契衡

契衡是面向中文合同的本机审查工作台。上传文本型 PDF、DOCX 或 TXT 后，可预览正文、确认合同类型和签约主体，并选择审查立场。审查工作台按章节、页码或段落定位正文，支持预览 PDF 原件及下载 DOCX、TXT 原件。

确认后，服务异步校验文档结构并整理本地结果。进度页显示节点状态、输出和耗时，断线或刷新后可恢复。要素抽取、风险规则与云端分析尚未接入，相关节点显示跳过，风险指标显示未就绪。首页示例按钮使用带说明的 V2 演示流程。

合同档案支持筛选、排序、重开、换立场重新审查及确认删除。重新审查创建独立记录。删除一条记录后，其他记录仍可访问它们共同引用的原件。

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
```
