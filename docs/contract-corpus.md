# 中文合同数据集构建与标注

## 复现版本

在仓库根目录使用 Python 3.11 的 `contract-risk` 环境。构建和校验均可断网执行，无额外 Python 运行依赖。下载仅用于初次获取公开合同源快照。已有版本可以从其 `sources` 子目录直接重建。

```powershell
$sourceDir = "D:/contract-risk-analyzer/storage/tests/01/issue-3/sources"
$datasetDir = "D:/contract-risk-analyzer/storage/datasets/zh-contracts-v2"
New-Item -ItemType Directory -Force $sourceDir | Out-Null
curl.exe --fail --location "https://htsfwb.samr.gov.cn/View?id=8c9b5b96-d6f9-437a-b82d-7e1872ae50ab" -o "$sourceDir/sales.html"
curl.exe --fail --location "https://htsfwb.samr.gov.cn/View?id=bbcf53a7-ef29-4191-b8c4-fae70a85f284" -o "$sourceDir/service.html"
curl.exe --fail --location "https://htsfwb.samr.gov.cn/View?id=2340996b-882d-47a4-b74d-c30784628737" -o "$sourceDir/lease.html"
conda run -n contract-risk python -m contract_corpus build --sources $sourceDir --output $datasetDir --version zh-contracts-v2 --seed 20261214 --variants 24
conda run -n contract-risk python -m contract_corpus verify $datasetDir
conda run -n contract-risk python -m pytest -p no:cacheprovider tests/test_contract_corpus.py --basetemp D:/contract-risk-analyzer/storage/tests/01/issue-3/pytest
```

已存在的产物目录会使构建失败。重建校验时指定一个新的输出目录。网页正文若改变，固定正文摘要会拒绝构建，需沿用原始快照或重新核对原文、选段并建立新版本。`--synthetic-only` 可用于纯离线开发和测试。

官方来源版本、发布机构、用途、网址及正文摘要记录在 `splits.json`。来源依次为京津冀地区工业品买卖合同（BTHF-2023-0102）、医疗美容消费服务合同（市场监管总局 2023 版）及城镇房屋租赁合同（市场监管总局 2025 版）。网站说明公开示范文本供公众查阅、下载和订约参照，产物保留出处和版本。[合同示范文本库使用说明](https://htsfwb.samr.gov.cn/National)

## 数据接口

- `manifest.json` 记录数据与结构版本、随机种子、仿真数、标签集合、字符计量单位和各文件 SHA-256。
- `splits.json` 以来源 ID 关联模板家族、合同类型、集合及来源元数据。官方文本固定为训练集。每类仿真合同的三个独立家族按种子排序，各分配到训练、验证、独立测试集之一，随后生成同组变体。下游仅读取训练数据训练，用验证集选型。独立测试集仅用于最终评估。
- `documents.jsonl` 每行一份合同，包含 `id`、`source`、`family`、`kind`、`split`、`text` 和 `clauses`。条款具有固定 `id`、原文 `text`、起止 `start/end`、`entities`、`bio` 和 `labels`。跨度统一使用 Unicode 码点的从零开始、左闭右开文档全局索引。官方原文取正文区域，移除网页标记和空行，裁剪每一行两端空白，保留行内空格。官方合同仅在配置列出的条款上有标注，正文中未列为条款的区间未标注。仿真合同的无类段以空数组表示。
- `quality.json` 按集合记录合同数、来源、类别频数、多标签条款数、自动校验覆盖及复核计数。文档与条款分别做跨集近重复检查。短文本检查归一化后的精确重复，长文本检查字符三元组 Jaccard 相似度，阈值为 0.85。条款额外以类型替换实体，避免字段替换掩盖模板泄漏。报告列出命中的候选、集合、ID 与相似度。
- `sources/` 保存本地官方 HTML 快照，包含在版本哈希校验中。

## 标注口径

| 实体 | 标签 | 边界 |
| --- | --- | --- |
| 主体 | `PARTY` | 合同当事人全称或明确角色称谓，去掉引导词和标点 |
| 金额 | `AMOUNT` | 数值及相连币种或单位 |
| 日期 | `DATE` | 绝对日历日期，保留年月日标记 |
| 期限 | `DURATION` | 时长数字及时间单位，排除“内”等修饰词 |
| 比例 | `RATIO` | 数字和比例符号，或完整中文比例短语 |
| 标的 | `SUBJECT` | 具体货物、服务或租赁物名称 |
| 地点 | `LOCATION` | 约定地点，排除“在”“到”等引导词 |

实体首字符是 `B-标签`，其余字符是 `I-标签`，其他字符是 `O`。同一字面值可有多处，每处使用独立绝对位置。禁止实体重叠、越过条款边界或与原文切片不符。重复段原文出现相互冲突的标注会被拦截。官方模板留白不生成实体，选择性空白条款的类别按模板已有语义标注。仿真的明确值在模板展开时同步记录精确位置。

条款类别为 `PAYMENT`（付款）、`PERFORMANCE`（履行）、`ACCEPTANCE`（验收）、`BREACH`（违约责任）、`CONFIDENTIALITY`（保密）、`TERMINATION`（解除）、`DISPUTE`（争议解决）。按条款实际语义赋类，允许一段同时描述付款和逾期责任等事项。同一条款与类别仅组成一个有效配对。

当前样本由代理配置条款范围和类别，实体由字段位置或规则生成，程序逐份复核。未运行独立模型复核、DeepSeek 增强或真实人工核验。验证和独立测试来自仿真家族，当前数据可用于训练流程与受控评测，对真实合同的泛化仍待评估。
