# 契衡

契衡是面向中文合同的本机审查工作台。当前可上传中文 TXT、预览全文、确认合同类型与签约主体、选择立场，并在重启后从首页「最近审查」重新查看已保存的正文。用户上传的合同目前停在确认阶段，示例按钮继续使用 V2 演示数据。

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

上传支持 UTF-8（可含 BOM）和 GB18030 的中文 TXT，单份最多 1 MiB。可在工作台选择或拖放文件。缺少签约主体时可在确认页补录。此链路无需模型或云端密钥。

前端开发时，可在两个终端分别启动 `python -m backend --storage-root $contractStorage --api-only` 和 `pnpm --dir frontend dev`。访问 Vite 输出的本机地址，API 请求代理到回环地址的 8765 端口。

## 验证

先按上文安装前端依赖，在仓库根目录执行以下命令。两类测试分别使用隔离 SQLite 数据库。Edge 测试使用人工编写的测试合同，覆盖非法输入后重选、三档桌面预览、确认和实际重启读取。

```powershell
python -m pip install -r requirements-dev.txt
$contractTests = Join-Path $contractStorage 'tests/01/issue-2'
New-Item -ItemType Directory -Force $contractTests | Out-Null
python -m pytest tests/test_documents.py -p no:cacheprovider --basetemp (Join-Path $contractTests 'pytest-api')
pnpm --dir frontend run typecheck
pnpm --dir frontend build
python frontend/preview.py
python tests/desktop_import.py --test-root $contractTests
```
