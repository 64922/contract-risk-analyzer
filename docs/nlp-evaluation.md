# 统一实体与关键条款离线评估

使用 Python 3.11 的 `contract-risk` 环境。依赖 PyTorch、Transformers 和 scikit-learn。模型均从本地加载。语料、训练配置和模型路径参见[数据文档](contract-corpus.md)和[BiLSTM 实验](bilstm-experiment.md)。运行编号创建后保留原产物。示例使用第 3 批已有权重。

## MacBERT 两组训练

按 [本机模型依赖](../README.md#本机模型)安装验收环境，按[数据文档](contract-corpus.md)准备 `zh-contracts-v2`，将 `$dataset` 指向该数据集，将 `$storage` 指向隔离产物根。公开 MacBERT 编码器采用固定提交 `a986e004d2a7f2a1c2f5a3edef4e20604a974ed1`，源权重 SHA-256 为 `db0506d985574b80c33eec1cf13bd4c130585568753175871095ca13dbad9e23`。把权重、配置和分词器放进下列 `$encoder` 目录。两个训练任务在同一 GPU 上依次运行，每次复现使用新的运行编号。

```powershell
$revision = 'a986e004d2a7f2a1c2f5a3edef4e20604a974ed1'
$encoder = Join-Path $storage "cache/macbert/$revision"
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:CUBLAS_WORKSPACE_CONFIG = ':4096:8'
foreach ($head in 'softmax', 'crf') {
    python -m contract_nlp.train_macbert --dataset $dataset --storage $storage --encoder $encoder --encoder-revision $revision --head $head --run-id "replay-macbert-$head" --epochs 6 --device cuda --seed 20261214
    if ($LASTEXITCODE -ne 0) { throw "MacBERT $head 训练失败" }
}
```

训练使用 128 字符窗口、32 字符重叠、批大小 8、梯度累积 2、FP16 混合精度和梯度检查点，按验证集选最佳轮次。各运行的 `experiments/<运行编号>/metrics.json` 保存逐轮耗时、损失、验证指标和显存，以及本机环境和完整训练参数。以本次训练权重做离线比较时，用新的训练和评测运行编号并生成新锁。正式工作台核对验收锁的固定摘要，继续读取已验收版本。

## 开发诊断与选型

关键条款的开发诊断与候选比较只读取训练和验证划分，固定协议见[第 3 批恢复开发协议](implementation/batch03-recovery-dev.md)。两个命令均不解析 `test` 划分，也不调用独立测试评估。运行编号创建后不可复用；下面示例中的编号是已有产物，复现时请替换为未使用过的新编号。

```powershell
$storage = "D:/contract-risk-analyzer/storage"
$dataset = "$storage/tests/03/recovered/zh-contracts-v2"
$revision = "a986e004d2a7f2a1c2f5a3edef4e20604a974ed1"
$diagRun = "batch03-recovery-dev-diagnostic-03"
$compareRun = "batch03-recovery-dev-compare-03"
conda run -n contract-risk python -m contract_nlp.development diagnose --dataset $dataset --storage $storage --run-id $diagRun
conda run -n contract-risk python -m contract_nlp.development compare --dataset $dataset --storage $storage --run-id $compareRun --encoder-revision $revision --device cpu
```

`diagnose` 生成 6 个按来源和模板家族隔离的开发折及共同对照，分别报告分段覆盖上限、分段内分类漏检和误检、金标段分类器诊断，并按折、合同类型和七类条款保存原始计数与指标，同时列出未对齐的预测段和未被逐行分段覆盖的标准条款。分段覆盖配对口径与条款跨度口径分开记录。`compare` 在相同折和种子上比较原逐行分段规则并集与固定 MacBERT 条款候选，按协议记录选择规则、数据来源、局限、负责人、原独立报告保留摘要和未查看新独立结果的时间点。

开发特征由固定编码器版本 `a986e004d2a7f2a1c2f5a3edef4e20604a974ed1` 的条款文本均值池化并做 L2 归一化，缓存在 `cache/clause-features/<编码器版本>/mean-l2-max512/<文本 SHA-256>.npy`。开发比较选中的候选为固定编码器向量、标准化后的七个独立逻辑回归二分类头（`C=3.0`，正类权重 6.0，阈值 0.5），训练和选择记录保存在对应 `experiments/<运行编号>/` 中。固定向量已超过开发安全余量，未启用 MacBERT 多标签微调。

## 正式锁定

```powershell
$storage = "D:/contract-risk-analyzer/storage"
$dataset = "$storage/tests/03/recovered/zh-contracts-v2"
$revision = "a986e004d2a7f2a1c2f5a3edef4e20604a974ed1"
$selection = "$storage/experiments/batch03-recovery-dev-compare-03/comparison.json"
$run = "batch03-recovery-01"
conda run -n contract-risk python -m contract_nlp.evaluation lock --dataset $dataset --storage $storage --run-id $run --bilstm-run bilstm-v2 --softmax-run batch03-macbert-softmax --crf-run batch03-macbert-crf --encoder-revision $revision --selection-file $selection --clause-mode classifier --clause-threshold 0.5 --device cpu --threads 2
```

`lock` 仍只读取训练和验证划分。它先核对开发选型记录的协议、开发清单摘要、语料摘要、编码器版本与文件摘要、条款头配置、选中候选、依据候选指标重算的保留与选取结果、原独立报告保留摘要及未查看新独立结果的标记，再在原始训练划分上拟合固定 MacBERT 条款向量与七个独立逻辑回归头，写入 `experiments/<运行编号>/clause-model.json`。`--clause-threshold` 只接受预声明的 `0.5`、`0.3`、`0.2`。条款模型 JSON 记录编码器版本及文件校验值、预处理参数（均值池化、L2 归一化、最大长度 512、截断）、阈值、标准化参数、七个头的系数与截距及训练配置。验证集对选中候选只用于验证报告和旧协议兼容的底线核对，不再承担候选遍历选型。实体主模型仍按验证集严格 Micro-F1 选择，平手按四组方法顺序。

锁记录写入 `lock.json`，验证集结果写入 `validation.json`。锁定前核对每个实体模型训练记录的语料、权重摘要和完整轮次，确认两组 MacBERT 的编码器版本、文件校验值、随机种子、训练参数及运行环境一致。锁记录涵盖语料清单、语料文件、各模型权重、分词器、训练报告、条款编码器文件、评估源代码、依赖版本、设备、开发选型摘要、条款模型摘要与配置、验证报告和阈值。复制选型命令返回的锁摘要，复核锁定记录后再启动独立测试。

```powershell
$lockHash = "<lock 命令输出的 lock_sha256>"
conda run -n contract-risk python -m contract_nlp.evaluation evaluate --dataset $dataset --storage $storage --run-id $run --lock-sha256 $lockHash
```

独立评估先核对摘要和环境，再读取测试集。四组方法使用相同的金标条款分段作为受控输入，以文档内全局字符起止位置和类别严格匹配实体。未标注区域的实体和自动分段导致的实体误差未计入该指标。每组预热一次后按合同计时，包含各条款的推理与位置转换，排除加载和汇总时间。报告提供每组总体、按要素类别及合同类型的 P、R、Micro-F1、计数与平均和 P95 耗时，硬件环境记录在锁和测试报告中。

关键条款识别从完整原文逐行分段，裁剪段落两端空白。以 Unicode 码点为单位保留全局左闭右开位置，只有与标准条款起止位置完全一致才能归入标准条款 ID。重复类别去重，同段不同类别分别计数。位置不符的预测进入精确率分母，分母为零时不达标。条款识别接口在 `sources` 中按类别保留规则（`rule`）和语义分类（`semantic`）来源，可同时记录两种来源。完全落在条款内的实体沿用原文位置。换行分段对跨行条款可能漏检，评估中保留该误差；开发折的分段覆盖和分类缺口已单独记录。

独立评估在读取测试集前核对锁定摘要、环境、开发选型清单与报告摘要，评分结束后再次核对锁定输入的摘要，再原子发布 `test.json`。同一运行编号只允许一个进程执行独立测试。结果已存在时拒绝覆盖，发布失败或崩溃后可在同一锁定配置下重试。关键条款微平均召回率底线为 65%，努力目标为 80%，实体严格 Micro-F1 努力目标为 80%。测试未达到条款底线时仍保留指标，命令返回 2。报告包含数据版本、合同类型规模、来源家族和标签复核。验证及测试是独立模板家族的仿真数据，使用程序校验，真实人工和独立模型复核均为零。最终独立测试只执行开发阶段固定的一份锁定候选，结果只能反映该语料和协议下的表现。
