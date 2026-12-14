# 六轮开发计划

本表使用 [Spec #1 的 GitHub Issue 编号](https://github.com/64922/contract-risk-analyzer/issues)，T 编号仅用于对照。每轮为独立调用，按[执行规范](execution-policy.md)验收并停下。表中列出全部直接依赖，不重复传递依赖。即使 #4 起初已解锁，也只在第五批领取。开始前按 GitHub 实际状态复核，发现变化先记录并解决，不擅自改变批次。

## 第 1 批 · 工程基础、数据与安全调用

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#2](https://github.com/64922/contract-risk-analyzer/issues/2) | T01｜正式工程初始化与首份合同审查 | 无 |
| [#3](https://github.com/64922/contract-risk-analyzer/issues/3) | T02｜中文合同数据集构建与标注体系 | 无 |
| [#14](https://github.com/64922/contract-risk-analyzer/issues/14) | T13｜DeepSeek 安全调用与脱敏机制 | 无 |

验证真实 TXT 上传、确认、保存与重启读取。审查三类语料来源、BIO 边界、条款多标签、分组划分和近重复报告。无密钥也可构建数据，付费增强仅在安全入口就绪且已授权后进行。测试零外发、脱敏失败、并发预算和超时。

验收标签为 `checkpoint-01`。

## 第 2 批 · 文档、档案与异步审查

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#5](https://github.com/64922/contract-risk-analyzer/issues/5) | T04｜PDF、DOCX 文档解析与原文定位 | #2 |
| [#6](https://github.com/64922/contract-risk-analyzer/issues/6) | T05｜合同档案与独立审查记录管理 | #2 |
| [#7](https://github.com/64922/contract-risk-analyzer/issues/7) | T06｜异步审查任务与实时工作流 | #2 |

三种格式真实解析并回查原文，覆盖表格、重复片段和无效文件。换立场重审、重启、删除互不污染。验证 SSE 重连、幂等、取消、失败重试和部分结果。协调共享数据库迁移。

验收标签为 `checkpoint-02`。

## 第 3 批 · 训练、条款识别与模型选择

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#8](https://github.com/64922/contract-risk-analyzer/issues/8) | T07｜规则基线与 BiLSTM-CRF 模型训练 | #3 |
| [#9](https://github.com/64922/contract-risk-analyzer/issues/9) | T08｜MacBERT 与 MacBERT-CRF 微调 | #3 |
| [#10](https://github.com/64922/contract-risk-analyzer/issues/10) | T09｜统一模型评估与关键条款识别 | #8、#9 |

先复核第一批数据版本与隔离结果。训练代码可以并行，按规则基线、BiLSTM-CRF、MacBERT + Softmax、MacBERT + CRF 顺序运行实验，固定可比条件，保存权重、曲线、显存和耗时。验证集选型后锁定配置，在独立测试集按标准条款标识与类别唯一配对计算微平均召回率。分母非零且至少 65% 才能通过，争取 80%。实体 Micro-F1 努力目标 80%。未达标时停止，禁止用独立测试集调参或编写规则。

验收标签为 `checkpoint-03`。

## 第 4 批 · 本地审查与实验展示

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#11](https://github.com/64922/contract-risk-analyzer/issues/11) | T10｜真实模型推理与合同原文联动 | #5、#10 |
| [#12](https://github.com/64922/contract-risk-analyzer/issues/12) | T11｜通用与专项风险规则引擎 | #11 |
| [#13](https://github.com/64922/contract-risk-analyzer/issues/13) | T12｜风险融合、评分与处理闭环 | #12 |
| [#18](https://github.com/64922/contract-risk-analyzer/issues/18) | T17｜NLP 实验中心与模型竞技场 | #10 |

在关闭云端的条件下验证真实模型加载、主体与类型修正、要素与原文双向定位。核验 20～30 条规则的正常、边界和异常用例、风险融合、可复算评分及处理记录。核查实验中心、BIO 与四组对比结果能追溯到实测。#18 可独立推进，推理与评测需错开。

验收标签为 `checkpoint-04`。

## 第 5 批 · 知识检索、多智能体与设置

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#4](https://github.com/64922/contract-risk-analyzer/issues/4) | T03｜法律知识库与 RAG 混合检索 | 无 |
| [#15](https://github.com/64922/contract-risk-analyzer/issues/15) | T14｜LangGraph 多智能体风险审查与依据核验 | #4、#7、#12、#14 |
| [#16](https://github.com/64922/contract-risk-analyzer/issues/16) | T15｜条款修订智能体与修改建议 | #13、#15 |
| [#17](https://github.com/64922/contract-risk-analyzer/issues/17) | T16｜合同智能问答与引用定位 | #4、#11、#14 |
| [#20](https://github.com/64922/contract-risk-analyzer/issues/20) | T19｜系统设置与运行状态管理 | #7、#14 |

对比三种检索的 Recall@5 和 MRR。验证三智能体工具权限、依据回查、证据不足提示、按需修订与采纳、问答隔离和引用定位。验证增强关闭、超时与失败降级、设备及服务状态。#4 和 #20 先行，#4 通过后可推进 #15 与 #17，#15 通过后再做 #16。

验收标签为 `checkpoint-05`。

## 第 6 批 · 报告与最终验收

| Issue | 实现任务 | 直接阻塞项 |
| --- | --- | --- |
| [#19](https://github.com/64922/contract-risk-analyzer/issues/19) | T18｜专业 A4 审查报告生成 | #16 |
| [#21](https://github.com/64922/contract-risk-analyzer/issues/21) | T20｜全链路测试、性能优化与交付 | #6、#17、#18、#19、#20 |

串行完成 A4 摘要、要素表、逐项风险页和长文分页。逐条核对 Spec 的 33 条用户故事，实测三类合同、三种格式、四组方法、检索及风险指标，风险 F1 努力目标 75%。完成桌面回归、性能与显存检查、整体代码审查、中文 README、启动脚本、复现命令、示例和验收报告。验收后停止，等待用户决定合并与发布。

验收标签为 `checkpoint-06`。
