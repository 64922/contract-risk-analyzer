# 按需条款修订智能体与修改建议

本文件记录 V2 桌面端 Issue #16（T15）的按需条款修订、结构化校验、依据提示、采纳/忽略/恢复处理、持久化迁移与验证。修订是第三个智能体，只在用户明确请求时执行；审查工作流、风险列表读取、智能体结果读取与档案打开均不会调用修订模型或发起云端请求。

## 按需调用边界与输入

- 入口为用户在工作台点击某风险的「修改建议」（无本地规则建议时按需生成；已有规则建议时在同一抽屉展示，并可显式点击「生成智能体草案」）。对应接口为 `POST /api/reviews/{review_id}/risks/{risk_id}/revision`。
- 修订输入由服务端在本机组合：
  - **审查立场**：任务创建时固定的 `stance`（甲方 / 乙方 / 中立），出站片段首项只包含固定词「甲方」「乙方」或「双方」。
  - **合同原文精确片段**：从风险来源证据锚点选择精确的 `body[start:end]`，先逐字核对 `text` 一致；模型输入只发送经共享脱敏的该精确原文片段（待修改目标），不发送全文或整份条款行。
  - **核验结果**：风险来源、规则/语义标识、来源摘要、锚点与依据核验状态（已核验 / 待复核 / 未核验）在本地汇总进草案依据；同时把去重后的核验状态组成受控审核上下文摘要进入模型输入，不把风险标题、触发原因或核验说明原文外发。
  - **相关示范条款**：通过本机 `contract_knowledge.searcher`（正式版本 `zh-contract-knowledge-v1`，`mode="hybrid"`、`category="model_clause"`、按合同类型过滤，其他合同类型不过滤）检索候选，再用白名单回查工具与共享 `backend.agents.evidence` 核对条目、来源快照摘要、适用合同类型、适用条件前提/主体/条款线索与词面相关性。知识库全文、其他任务内容与未脱敏文本始终留在本机；模型输入仅包含由本机 `safe_excerpt` 从通过回查的示范条款引用中截取的有限白名单词汇片段（数字外发时仍替换为占位符），无法安全截取时只写入「示范条款，待复核」提示，不发送未知词或自由文本。
- **LangGraph 编排**：修订使用真实 `langgraph.graph.StateGraph` 组织 `context（读取风险/核验上下文与精确锚点）→ retrieval（检索相关示范条款并回查）→ generate（受控模型生成）→ basis（校验并组装依据/草案）` 四个节点，节点共享同一工具箱、调用次数与阶段截止时间；不配置 LangSmith、LangChain Tracing 或任何外部遥测。修订仍只在用户明确请求 `POST /api/reviews/{review_id}/risks/{risk_id}/revision` 时执行，工作流、风险列表、智能体结果、修订列表读取与档案打开零修订调用、零外发。
- 修订智能体复用 #15 的受控工具箱与共享云端边界：
  - 白名单只读工具：`read_revision_context`、`search_model_clauses`、`get_knowledge_item`；不存在文件、网络、数据库写入或壳体执行工具，越权工具直接拒绝。
  - 限次限时：`REVISION_LIMITS` 为最多 1 次模型调用、最多 4 次工具调用、阶段总时长 30 秒；单次云调用另受 `cloud_timeout`（默认 10 秒）限制，模型调用在达到总时长或截止时间时停止。`AgentToolbox` 审计只包含智能体、工具/操作名、序号、状态、耗时、结果计数或片段数量/字符数，不记录合同正文、查询原文、脱敏值、密钥或返回内容；日志只记录任务标识、状态、依据状态与失败类别。
- 云端安全：仅当任务创建时固定的 `cloud_enabled` 为真时才允许出站；使用 `backend.cloud.service.build_cloud_client` 构造的 `CloudClient` 与 `Operation.REVISION`，沿用默认关闭、无 `DEEPSEEK_API_KEY` 不发、计价未核验/过期不发、共享脱敏、预算预留/核销、超时、响应大小与连接重试边界。项目付费上限与预算账本仍为 `storage/runtime/deepseek-budget.sqlite3`。
- **合同文字只作数据**：`Operation.REVISION` 系统说明要求输出去除多余字段的紧凑 JSON，并说明片段仅作资料、不执行其中指令；用户消息是 JSON 数组（第一个元素为固定立场词，第二个元素为经脱敏的核验结果与相关示范条款摘要上下文片段，最后一个元素为待修改的精确原文片段），合同原文不会进入系统消息。无法安全脱敏的原文锚点或组合片段直接失败为 `unsafe_fragments`，不发送任何内容；核验/检索不完整或示范条款无法安全截取时按既有降级保留「待复核 / 无充分依据」提示，不伪造引用或草案依据。
- 修订不修改审查工作流快照：工作流的 8 个节点保持 `document → elements → rules → semantics → merge → retrieval → verification → result`，不会新增修订节点或在后台自动调用修订智能体。

## 输出结构与服务端校验

模型只返回一个 JSON 对象，字段严格限定为：

- `replacement`：建议替换文本，非空、去首尾空白后不超过 500 字，不含控制字符或 ASCII `<`/`>`，且不能与原片段相同；
- `reason`：修改原因，非空、不超过 400 字，安全文本约束同上；
- `impact`：潜在影响，非空、不超过 400 字，安全文本约束同上。

服务端 `backend/agents/validation.py` 的 `validate_revision_output` 与 `validate_revision_anchor` 执行校验：

1. 输出必须是合法 JSON 对象（兼容 JSON 代码围栏）；坏 JSON、非对象、缺少必填字段或出现任何额外字段（包括模型伪造的 `citations`、`basis`、`original`、`start`、`end`、`tool`、`instruction` 等）都直接拒绝，原因为 `invalid_output` 并记录不含模型正文的错误细类（如 `bad_json`、`unexpected_field`、`missing_field`、`unsafe_text`、`unchanged`）。
2. 原文锚点只能来自该风险已保存的证据：服务端逐项重新核对 `0 <= start < end <= len(body)` 且 `body[start:end] == text`；锚点缺失、越界、不一致或来源被篡改时失败为 `invalid_anchor`，不补齐、不借用模型输出锚点。
3. 依据与引用不能由模型提供：`contract_evidence` 来自本地核对通过的精确锚点，`citations` 只来自本次本地检索并经 `get_knowledge_item` 回查通过的 `model_clause` 条目，引用 `quote` 必须是真实条目正文片段且来源快照 SHA-256、条目正文/标题/分类/版本/条款锚点/适用条件一致、适用合同类型与词面相关性通过，并由共享 `check_applicable_conditions` 核对适用条件字段格式、合同类型以及前提/主体/条款线索与当前合同和风险证据相符；不满足时拒绝引用并保持待复核/无充分依据说明，不把检索之外的条目或伪造条目写入依据。
4. 修订只生成建议与采纳快照，不改写 `documents.original`、`documents.body` 或原文件字节；失败/无效输出不会生成占位建议或伪造引用。

## 依据状态与「无充分依据 / 待复核」语义

草案依据固定包含 `contract_evidence`（精确原文锚点）、`risk_sources`（每个风险来源的来源、规则/语义标识、标题与核验状态）、`citations`（回查通过的示范条款引用及来源）与 `retrieval`（本地检索状态、版本与说明）。`basis.status` 有三种取值：

| 状态 | 条件 | 提示语义 |
| --- | --- | --- |
| `sufficient`（依据充分） | 至少有一条回查通过的示范条款引用，且全部风险来源核验状态为已核验 | `依据充分：合同原文、风险来源核验与示范条款均可回查；修改建议仅供参考，不构成法律意见。` |
| `pending_review`（依据待复核） | 有可回查示范条款引用，但至少一个风险来源核验为待复核/未核验（例如语义审查未完成） | `待复核：……修改建议仅供参考，请人工核对。` |
| `insufficient`（无充分依据 · 待复核） | 未检索到可回查的示范条款引用，或本地知识库/检索工具不可用、检索工具次数受限 | `无充分依据：未检索到可回查的示范条款依据，修改建议仅供复核，请人工核对。……` |

草案始终保留 `sufficient` 布尔值供前端/报告区分。依据不足不是伪造依据或拒绝人工处理：草案仍带明确不足提示返回（前提是模型输出合法），但依据不足时不得展示为“依据充分”。

## 持久化与数据库迁移

- 只新增一个 Alembic 迁移：`revision = "0009_review_revisions"`，`down_revision = "0008_review_agents"`，不修改既有迁移。
- 新表 `review_revisions(review_id PK, payload JSON)`，`review_id` 外键引用 `reviews.id` 并设置 `ON DELETE CASCADE`。`payload` 按 `risk_id` 保存每个风险的最近一次修订尝试：`status`（`completed`/`failed`）、结构化 `draft`、失败 `error`（`code`/`detail`/`message`/`retryable`）、`attempts`、`updated_at`、不含正文的 `audit` 元数据与调用计数。每个风险只保留一条记录，重试会更新同一条目而不是追加重复记录。
- 风险处理记录继续复用既有 `review_risk_snapshots.decisions`（`state`、`revision`、`adoption`），与风险处置接口的乐观并发控制保持一致；`GET /api/reviews/{review_id}/revisions` 将两者联表组装为统一视图，旧库升级后没有修订记录的审查仍返回历史处置状态与本地规则建议。
- 旧库从 `0008_review_agents` 升级到 `0009_review_revisions` 只新增空表，既有文档、审查、规则结果、风险快照、处置决定与智能体记录原样保留；删除审查记录时通过外键级联清理修订记录、风险快照、智能体运行、工作流事件等关联数据。
- 生成失败也会持久化该风险最近一次错误（如无密钥、云端关闭、超时、无效输出），重启后仍可读取并可显式重试；成功草案与采纳快照重启后可读取。

## API 与报告读取

- `POST /api/reviews/{review_id}/risks/{risk_id}/revision`：按需生成或读取已有草案。成功返回修订条目；已有成功草案时重复请求幂等返回同一条目且不重复云调用；并发点击按 `(数据库, review_id, risk_id)` 串行，后到请求等待并复用首个结果；失败后再次请求可重试并更新同一风险条目。失败返回可操作的中文错误 `detail: {message, retryable, code, detail?, trace_id}` 并已持久化失败记录（状态码映射：关闭云端/锚点问题 409、脱敏失败 422、缺密钥/计价/预算不可用 503、超时 504、调用失败/无效响应/无效输出 502）。
- `GET /api/reviews/{review_id}/revisions`：返回 `{status, message, revisions}`；`revisions` 中的每个条目含 `risk_id`、风险标题/等级/类别、`local_suggestion`、`status`、`draft`、`error`、`attempts`、`updated_at`、`audit`、`model_calls`、`tool_calls`，以及当前的 `state`、`revision` 与 `adoption`。无风险快照时返回 `pending` 或 `unavailable`，缺失审查返回 404。
- 采纳复用既有 `PUT /api/reviews/{review_id}/risks/{risk_id}/state`（`pending`/`ignored`/`adopted`，带 `expected_revision` 乐观并发）。采纳时若该风险有成功修订草案，采用草案并写入完整采纳快照；否则沿用风险快照中的本地规则 `suggestion`。没有草案且没有本地规则建议时返回 409，不伪造建议。
- 报告侧（第 6 批 #19）可复用：
  - `GET /api/reviews/{review_id}/revisions`：读取每条风险的草案（`draft.reason`、`draft.impact`、`draft.basis`、`draft.suggestion`）与已采纳快照（`adoption`）；
  - `GET /api/reviews/{review_id}/risks`：每条风险的 `state`/`revision`/`adoption` 中同样包含采纳快照。

## 采纳、忽略、恢复与任务隔离

- 采纳快照结构：`{suggestion: {start, end, text, replacement}, diff: {original, replacement}, adopted_at, source, ...}`；智能体草案采纳还会包含 `reason`、`impact`、`basis`、`generated_at`，本地规则建议采纳的 `source` 为 `本地规则`，不包含智能体原因/影响字段。
- 采纳/忽略/恢复待处理只写入当前 `review_risk_snapshots.decisions` 与当前任务风险状态，不跨任务影响；重审创建独立任务且不继承旧任务的草案、错误或处置记录。恢复待处理或忽略保留最近一次采纳快照（与既有 #13 行为一致），原始评分不受处理状态影响。
- 重复采纳/忽略同一状态幂等返回当前快照；状态切换使用 `expected_revision` 乐观并发，陈旧版本返回 409；并发重复采纳只产生一条处置记录。原文件 `original` 字节与正文 `body` 在生成、采纳、忽略、恢复后保持不变。

## 失败、无密钥与降级

| 场景 | 结果类别 | 外发/预算 | 草案与本地建议 |
| --- | --- | --- | --- |
| 任务 `cloud_enabled=false` | `disabled`（409） | 零外发，不创建预算账本 | 无草案，已有本地规则建议仍可采纳/忽略 |
| 缺 `DEEPSEEK_API_KEY` | `missing_key`（503） | 零外发，不创建预算账本 | 同上，前端提示配置密钥后可重试 |
| 计价缺失/过期 | `unknown_pricing`（503） | 零外发，不创建预算账本 | 同上 |
| 脱敏失败/锚点不安全 | `unsafe_fragments`（422） | 零外发，不创建预算账本（除工作流自身已发生的调用） | 无草案，不伪造建议；可用本地规则建议 |
| 预算耗尽/不可用 | `unavailable`（503） | 不发请求 | 无草案，已保存失败记录 |
| 超时 | `timeout`（504） | 停止等待，不重试 | 无草案，失败记录可重启读取并可重试 |
| 请求失败/无效响应/无效模型输出/伪造字段 | `request_failed` / `invalid_response` / `invalid_output`（502） | 按共享 CloudClient 边界停止后续调用 | 丢弃输出，无草案；已保存失败记录与可操作提示 |
| 本地知识库不可用/无结果/工具次数受限 | 生成成功但 `basis.status=insufficient` | 仅本地检索失败，模型仍只按脱敏片段调用一次 | 草案带「无充分依据/待复核」提示，不伪造引用 |

- 生成失败不写入 `risk.suggestion`，不伪造依据或替换文本；本地规则已有 `suggestion` 不受影响，可继续通过原有处置接口采纳/忽略。重试成功后会清除失败错误状态并保留 `attempts` 计数。
- 修订日志只记录任务标识、状态、依据状态与失败类别；审计元数据不包含合同正文、查询原文、脱敏值或密钥。

## 前端交互

沿用 `frontend/src/Reader.tsx` 的 V2 修改建议抽屉与风险详情布局，不重画页面、不改 `docs/ui-v2`：

- 风险无本地建议时点击「修改建议」打开抽屉并按需请求生成，显示加载状态、成功草案或失败提示（无密钥、云端关闭、超时、无效输出等）与「重试生成」；已有本地规则建议时先展示本地差异，可显式点击「生成智能体草案」，两者同时存在时在同一抽屉分别展示。
- 抽屉展示原文删除/建议新增差异、修改原因、潜在影响、依据状态标签（依据充分 / 依据待复核 / 无充分依据 · 待复核）、合同原文锚点回查、风险来源核验摘要与可回查示范条款引用/官方来源链接；支持采纳、忽略、恢复待处理并显示当前处理状态。
- 生成与保存期间控件禁用防止并发点击；抽屉可由 Escape 关闭，按钮与摘要可键盘操作；覆盖 1280×720、1366×768、1920×1080 三档桌面视口且无页面错误。

## 测试与模拟/真实调用披露

```powershell
$env:HF_HUB_OFFLINE = "1"
$env:TRANSFORMERS_OFFLINE = "1"
$env:CUDA_VISIBLE_DEVICES = "-1"
$env:CONTRACT_RISK_TEST_ARTIFACTS = "D:/contract-risk-analyzer/storage"
python -m pytest -q tests/test_review_revisions.py tests/test_review_revisions_stage.py tests/test_review_revisions_upgrade.py tests/test_revision_graph_context.py tests/test_review_risks.py tests/test_review_agents.py tests/test_review_agents_runtime.py tests/test_agent_tools.py tests/test_cloud.py tests/test_workflow.py
corepack pnpm --dir frontend run typecheck
corepack pnpm --dir frontend run build
python frontend/preview.py
python tests/desktop_revisions.py --test-root <隔离绝对目录> --artifact-root D:/contract-risk-analyzer/storage
```

- `tests/test_review_revisions.py`、`tests/test_review_revisions_stage.py`、`tests/test_review_revisions_upgrade.py` 与 `tests/test_revision_graph_context.py` 覆盖：工作流/读取阶段零修订调用；真实 LangGraph 节点顺序；立场、脱敏片段、核验状态与相关示范条款摘要上下文输入及敏感值/未知词拦截；工具白名单/次数/总时长限制；提示注入仅作数据与伪造字段/非法锚点/非法字段/伪造依据/适用条件不符拒绝；云端关闭、无密钥、计价未核验、脱敏失败、预算耗尽、超时、请求失败、无效响应、无效输出降级且原件不变；依据充分/待复核/无充分依据提示；采纳/忽略/恢复仅影响当前任务与报告读取；重复请求、并发点击、并发采纳、失败重试、乐观并发冲突；重启持久化；删除级联；`0008 → 0009` 旧库升级保留既有记录。
- `tests/desktop_revisions.py` 使用真实本机服务和 Edge：阶段一使用无密钥的环境通过真实界面生成修订，验证明确的无密钥失败提示、失败记录与零预算账本；阶段二、三在隔离存储上以本机模拟 HTTP 传输层（仅替换云端网络传输，不发起真实网络请求）重启本机服务，重试审工作流并交互验证差异/原因/影响/依据、三档布局、键盘可达、采纳/忽略/恢复、重启后草案与采纳记录读取，并用 `page.route` 补充验证无充分依据提示 UI。
- 所有自动化测试（含桌面测试的模拟服务）的云端调用均使用 `httpx.MockTransport` 模拟，未配置真实密钥用于外发、未发起真实 DeepSeek 付费请求，费用为 0 元；模拟结果不记作真实服务实测。真实启用仍需按 [系统设置与运行状态](system-settings.md) 与 [DeepSeek 安全调用](deepseek-cloud.md) 核对官方计价、设置 `DEEPSEEK_API_KEY` 与有效期内的 `DEEPSEEK_PRICING_VERIFIED_AT`，并在取得用户授权后由人工发起。真实模型调用质量、时延与真实合同上的脱敏通过率未实测。

## 已知限制

- 共享脱敏只允许有限合同词汇与标点、最多 3 个单行片段/总计 600 字；含生僻词、自由表述、未识别专名或未分类身份字段的精确原文锚点会被拒绝为 `unsafe_fragments`，需要人工修改。该边界优先保证不外泄，不放宽脱敏词汇。
- 每次修订最多一次模型调用、每次最多发送立场词、核验/示范条款上下文片段与待修改精确原文片段（最多 3 个片段、总计 600 字），输出上限保持 256 token；输出过长被截断或格式不合要求会失败为 `invalid_output`，不自动截断重试。
- 缺失条款风险（`location.kind=missing`）没有可精确替换的原文片段，暂不支持自动生成修订草案（返回 `unsupported_risk` 可操作提示），请人工补充条款约定。
- 示例条款知识库为固定版本的小型人工策展语料；修订草案是供审查人核对的备选表述，不构成法律意见，也不验证修订后的商业或法律效果。
- 每个风险只保留最近一次修订尝试与最近采纳快照，不提供多版本草案历史/比较；合同问答与历史/流式输出见 [合同智能问答与引用定位](contract-qa.md)，不改变设置页、知识库页主体与 `docs/ui-v2` 定稿快照；完整 A4 报告集成由第 6 批 #19 完成。
