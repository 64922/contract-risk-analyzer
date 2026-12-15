# 规则基线与 BiLSTM-CRF

在已安装 PyTorch 和 safetensors 的 `contract-risk` 环境中从仓库根目录运行。数据目录指向已校验的 `zh-contracts-v2` 冻结版本。若原数据目录缺件，可使用校验摘要一致的恢复目录 `$storage/tests/03/recovered/zh-contracts-v2`。为每次运行指定新的编号。

```powershell
$storage = "D:/contract-risk-analyzer/storage"
$dataset = "$storage/datasets/zh-contracts-v2"
python -m contract_nlp rule-baseline --dataset $dataset --storage $storage --run-id rules-v2
python -m contract_nlp train-bilstm --dataset $dataset --storage $storage --run-id bilstm-v2 --device cuda --seed 20261214 --epochs 15 --batch-size 32
python -m contract_nlp predict --model-dir "$storage/models/bilstm-crf/bilstm-v2" --text-file "clause.txt"
```

规则基线读取验证集，BiLSTM-CRF 用训练集学习字符词表和权重。每轮在验证集记录损失及严格跨度指标，保存实体 Micro-F1 最高的权重，同分时优先选择验证损失较低的一轮。训练和选型命令均不使用独立测试集，尚需与其他候选模型完成统一评估。

`experiments/<运行编号>/epochs.jsonl` 在训练过程中逐轮写入损失、验证指标、耗时和 CUDA 显存峰值。训练结束后 `metrics.json` 记录数据和权重摘要、代码提交、环境、全部参数、最佳轮次和重载示例。规则基线仅生成 `metrics.json`。模型目录保留 `config.json`、`vocab.json` 和 `weights.safetensors`。同一参数和版本在相同软硬件上启用 PyTorch 确定性算法。GPU 硬件及 PyTorch 版本应随实验一起记录。

推理接受 UTF-8 原文，返回按 Unicode 码点计数、左闭右开的实体跨度，可据此切出原文。跨窗口条款以重叠区中点拼接模型输出，再对完整序列进行 BIO 约束解码。省略 `--model-dir` 时使用规则基线。
