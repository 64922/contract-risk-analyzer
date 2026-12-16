# 系统设置与运行状态管理

本机设置和运行状态由 FastAPI 提供，V2 系统设置页直接读取真实接口。设置仅影响后续新建审查的默认值，不修改任何历史审查记录或任务快照。本模块不新增数据库迁移，不展示凭据、预算或费用。

## 设置存储与接口

设置保存在与 SQLite 数据库同级的运行目录：`<database.parent>/settings.json`。常规启动时数据库位于 `storage/runtime/contracts.sqlite3`，即文件为 `storage/runtime/settings.json`。写入采用同目录临时文件、`fsync` 后 `os.replace` 原子替换；写入失败保留原文件并清理临时文件。

文件结构固定为：

```json
{
  "cloud_enhancement_default": false
}
```

- 云端增强默认开关默认关闭（`false`），只有该字段，布尔值严格校验，不允许多余字段或字符串/数字替代。
- 文件缺失时返回安全默认值；文件损坏、超出大小限制、字段缺失或类型不符时按 `false` 降级，并在响应中给出固定提示，下一次成功保存会原子修复文件。
- 读取或写入文件不触碰 `reviews.cloud_enabled`、审查任务快照或风险快照。

接口：

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| GET | `/api/settings` | 返回 `{"cloud_enhancement_default": bool, "source": "default"\|"stored"\|"safe_default", "warning": string\|null}`。 |
| PUT | `/api/settings` | 请求体只能包含 `cloud_enhancement_default` 布尔值；成功返回与 GET 相同结构，非法请求返回 422，过大返回 413，磁盘写入失败返回 503，错误详情含 `message`、`retryable`、`trace_id`。 |
| GET | `/api/system/status` | 返回 GPU/CUDA、本地模型、磁盘与本机记录状态，每部分含来源和不可用原因。 |
| POST | `/api/cloud/test` | 按当前默认开关发起受安全边界约束的最小连接测试，只返回固定 `status` 与可操作 `message`。 |

后续任务读取默认开关时使用 `backend.settings.cloud_enhancement_default(database)` 或 `load_settings(database).settings.cloud_enhancement_default`。任务创建时应把当时的默认值写入该任务的 `cloud_enabled`（或确认页选择结果）后固定，之后切换全局开关不得回写历史任务。

## 运行状态字段与来源

`GET /api/system/status` 返回四个部分，每部分有 `source`，不可用时给出固定 `reason`：

- `gpu`：在状态请求时检查当前 Python 环境的 `torch`。导入失败、未启用 CUDA 构建、`torch.cuda.is_available()` 为假或读取设备异常时返回 `status: "unavailable"` 与固定原因，不把未启用 CUDA 的构建或仅有硬件型号当作可用 GPU；可用时返回实际设备名、CUDA 版本、torch 版本与显存总量。不会加载模型或安装 GPU 依赖。
- `models`：固定四项 `MacBERT-CRF`、`BiLSTM-CRF`、`MacBERT`（对应锁定的 MacBERT + Softmax 实体模型）及 `BGE 中文向量模型`。前三项核对 `storage/experiments/batch03-recovery-01/lock.json` 摘要与锁定权重/配置文件摘要；文件缺失或摘要不符时标记不可用。BGE 仅检查固定版本缓存目录 `storage/cache/bge-small-zh-v1.5/8399f11f8da998fe932df2684586c92024219d05/` 的 `config.json`、`model.safetensors`、`tokenizer.json` 非空存在，目前没有锁定摘要校验，状态中已注明。`available` 表示文件与锁定校验可用，`loaded` 表示当前 API 服务进程内是否已实际加载；实验中心竞技场加载的实体模型会标记为已加载，审查步骤在独立子进程中加载不会虚报为当前进程已加载，状态接口本身不加载模型。知识库、合同问答、条款修订与审查检索统一通过 `backend.knowledge_runtime.KnowledgeRepository` 加载/校验检索器，成功取得检索器后调用 `backend.model_state.mark_model_loaded("bge")` 标记进程内已加载，清单校验失败会清空检索器缓存且不标记。未发生任何检索加载的进程返回 `loaded=false`。
- `storage`：对 storage 根目录所在磁盘调用 `shutil.disk_usage`，返回总容量、已用、可用字节数；读取异常时返回不可用原因。
- `records`：从本机 SQLite 统计审查记录条数，以及 `reviews.pending_count` 合计的待处理风险数量；数据库不可读或未初始化时返回不可用原因。该接口不回显密钥、令牌、预算账本或费用。

## 云端连接测试与安全边界

`POST /api/cloud/test` 不接收请求体，使用当前保存的 `cloud_enhancement_default` 作为 `enabled`，通过共享入口 `backend.cloud.service.build_cloud_client` 构造现有的 `backend.cloud.CloudClient`，仅以固定测试片段 `甲方应支付货款。` 和 `Operation.DEMO` 调用 `complete`，并传 `SensitiveValues(empty_categories_verified=True)`。沿用客户端既有边界：

- 默认关闭时不发送。
- 未配置有效 `DEEPSEEK_API_KEY` 时不发送。
- 片段无法脱敏时不发送。
- 未配置有效期内已核验计价（`unknown_pricing`）时不发送。
- 预算预留不可用或不足时返回固定的不可用状态，不发送且不展示额度或费用。
- 超时、传输失败、响应不符合约定均返回固定脱敏状态；不返回密钥、异常原文、请求内容、模型输出、预算或费用。

响应固定为 `{"status": "...", "message": "..."}`，状态包括 `ok`、`disabled`、`missing_key`、`unsafe_fragments`、`unknown_pricing`、`timeout`、`request_failed`、`invalid_response`、`unavailable`。接口只返回固定中文提示。

### 供后续 #15、#17、#16 复用的云配置入口

使用 `backend.cloud.service`：

```python
from backend.cloud.service import build_cloud_client

client = build_cloud_client(
    storage_root, enabled=task_cloud_enabled, timeout=10.0,
)
result = await client.complete(Operation.REVIEW, fragments, sensitive)
```

- `task_cloud_enabled` 必须来自该任务已固定的 `cloud_enabled`（新建任务可用 `backend.settings.cloud_enhancement_default(database)` 取当时默认值），不要直接用当前全局开关覆盖历史任务。
- `build_cloud_client` 在未显式传入 `pricing` 时读取环境变量 `DEEPSEEK_PRICING_VERIFIED_AT`（带时区的 ISO 8601 时间）与本文件记录的已核验高峰费率（输入 2 微元/ token、输出 8 微元/ token，即每百万 token 2 元与 8 元）构造 `VerifiedPricing`；缺失、格式错误、无时区、过期或未来时间都会由 `CloudClient` 返回 `unknown_pricing` 且不发送。计价依据见 [DeepSeek 安全调用](deepseek-cloud.md)。
- 测试可注入 `transport=httpx.MockTransport(...)`；验收与开发测试均不发起真实付费调用。

**未实测披露**：本批没有配置真实密钥，没有执行真实 DeepSeek 连接测试或任何付费请求；上述连接测试与后续入口仅通过模拟传输验证。真实启用前需按 `docs/deepseek-cloud.md` 重新核对官方计价与模型限制，并在授权后设置 `DEEPSEEK_PRICING_VERIFIED_AT`。连接测试在真实启用且配置有效时会产生最小付费调用。

## 验证

```powershell
conda run -n contract-risk python -m pytest -q tests/test_settings.py tests/test_system_status.py tests/test_cloud_settings.py tests/test_cloud.py
corepack pnpm --dir frontend run typecheck
corepack pnpm --dir frontend run build
python frontend/preview.py
python tests/desktop_settings.py --test-root <隔离绝对目录> --artifact-root <storage 绝对路径>
```

`tests/test_settings.py` 覆盖默认值、保存与重启恢复、非法输入、损坏设置安全降级、原子写入失败以及历史审查与工作流快照不变；`tests/test_system_status.py` 覆盖 GPU/CUDA 不可用与可用、模型缺失/锁定失败/加载状态、磁盘与记录读取及不泄露凭据与预算；`tests/test_cloud_settings.py` 覆盖连接测试关闭、无密钥、计价、脱敏、超时、失败、成功模拟、预算耗尽及出站载荷；`tests/test_cloud.py` 另覆盖共享云配置入口。`tests/desktop_settings.py` 通过真实本机服务和 Edge 覆盖设置页加载、错误重试、开关保存与重启保留、无密钥连接测试、历史记录不变与三档布局；离线 `file://` 预览状态由 `frontend/preview.py` 检查。
