# 面试讲解与追问

## 30 秒介绍

> ProcureOps Copilot 是一个面向供应商准入和合同审查的可审计 Agentic RAG。项目把确定性采购状态机和 LangGraph 调查 Agent 分开：状态机管角色、材料 Gate 和最终业务动作，Agent 根据当前供应商事实或合同差异动态规划调查、逐轮调用只读工具，并用 Evidence Contract 判断每个 Investigation 是否真正有证据；缺口只触发目标调查项的查询改写和 Hybrid 重试。系统还保存 PostgreSQL Checkpoint、Evidence Ledger、不可变 Review、输入/知识指纹和完整 Trace。

## 三分钟讲解顺序

1. 业务问题：采购和法务需要可审计决策链，不是自由聊天。
2. 架构边界：确定性状态机做审批，Agent 只做调查和解释。
3. Agentic 机制：动态 Investigation、一步一工具、Observation、定向 Re-plan、Citation Verification。
4. RAG：RBAC 前置过滤、BM25/BGE/pgvector、document-level RRF、Adaptive Router。
5. 失败驱动：初版评测 12/24，修复后独立评测 23/24；原失败保留并继续修。
6. 量化结果：自然场景证据完整 Case 100% vs single-pass 87.5%；8/8 受控恢复；Adaptive 相对 Hybrid 平均延迟 -40.64%。
7. 工程化：迁移、Redis/RQ、83.48% coverage、集成测试、CI/CodeQL/Dependabot。
8. 边界：作者构造集、确定性对照运行，不冒充 LLM 或企业真实准确率。

## 高频追问

### 1. 采购问题最终不就是“能不能通过”吗，为什么算 Agentic？

最终业务动作固定，不等于调查过程固定。同一个“能否推进”输入可能分别涉及主体真实性、单一来源、系统权限、个人数据、AI 基础模型、续费价格或预算变更。Planner 从本次事实生成 Investigation；明确单主题可一轮结束，复合主题会拆成多个证据目标，证据缺口才修订。固定的是审批边界，不是问题清单和工具顺序。

### 2. 为什么不用普通 Workflow？

状态机当然应该是 Workflow，因为审批规则必须确定。Agent 只放在开放程度较高的调查层：输入主题组合、检索表达、下一工具和证据缺口难以用一条固定 DAG 覆盖。项目不是用 Agent 替代所有规则，而是把 Agent 放在规则难以穷举、又能被证据约束的区域。

### 3. Agent 到底自主决定什么？

在模型模式下，它可以提出目标、调查项、下一工具、查询修订和回答结构；每个输出都要通过 Pydantic、工具白名单、角色权限、执行预算和 Evidence Contract。最终状态跳转、供应商选择和法务通过不在模型权限内。

### 4. deterministic fallback 还是 Agent 吗？

它运行同一个有状态条件环，调查项仍随输入变化、下一动作仍依赖观察、缺口仍触发修订，因此可以验证编排语义。但它不是 LLM autonomy。Trace 明确标记 `deterministic_fallback`，正式对照实验只解释为控制契约，不解释为模型准确率。

### 5. 为什么正式 Agentic 对照评测不用真实模型？

这轮要隔离验证“编排与证据机制是否真的有用”。如果同时更换数据、Prompt、模型和检索，很难归因。确定性 formal 先验证目标绑定、证据完整和因果恢复；真实模型质量应使用单独 frozen set、多次重复和成本预算评测，不能把历史模型数字混入当前结论。

### 6. 受控恢复是不是作弊？

如果与自然场景混算就是误导，所以项目单独报告。Fixture 只让目标 Investigation 的首次检索返回一次空结果，不向 Planner 泄漏目标；随后释放，重试仍需通过真实 BGE/pgvector 命中真实制度。它证明“观察缺口 → 同目标修订 → 查询变化 → Hybrid → 证据恢复”的因果链，不代表自然故障率。

### 7. 怎么证明 Agentic 比 single-pass 有用？

16 条无故障注入自然场景中：

- Agentic evidence group coverage 100%，single-pass 96.88%。
- 证据完整 Case 100%，single-pass 87.5%。
- 2 胜、14 平、0 负。

提升集中在采购复合问题；法务自然场景持平。Agentic 平均检索轮次更多，因此结论是“对复合证据任务有价值”，不是“所有查询更快”。

### 8. 为什么正式结果只有 23/24？

唯一失败不是检索漏证据，而是比较工具在 6 文档截断时漏掉一份已检索到的保密制度。保留 23/24 报告，然后在邻近实验逻辑快照后修复为 evidence-hint-first、最多 10 文档，并加回归测试。没有回写数据或重跑成 24/24。

### 9. 为什么 Hybrid 反而没有比 BM25 好？

制度语料的标题和术语很强，BM25 已经是高基线；语义召回会增加一些跨主题候选。封存检索测试中 Hybrid Recall@5 比 BM25 低 0.56pp、nDCG 高 0.05pp，差异很小但延迟约 6.4 倍。于是项目没有强推“向量必然更强”，而是用 Adaptive 只在复杂查询调用语义路径。

### 10. Adaptive 是否证明不降质？

没有。点估计 Recall@5 与 BM25 都是 0.8431，但 paired cluster bootstrap 95% CI 下界为 -2.22pp，略低于预注册 -2pp 非劣边界。简历可以写点估计和平均延迟，不写“统计非劣通过”。

### 11. Adaptive 为什么能减少成本？

Router 根据具体文档锚点、关键词列表、查询范围、词法排名置信度和 retry round 选择路径。60 条检索测试中有 39 条跳过语义检索，语义调用率 35%；平均延迟 92.49ms，相对全量 Hybrid 155.82ms 降低 40.64%。

### 12. 为什么使用 BM25 + pgvector + RRF？

- BM25 适合制度标题、专有名词和明确红线。
- BGE/pgvector 处理改写、隐式和多信号查询。
- RRF 不要求校准两种分数尺度，且比直接加原始分数更稳定。
- document-level fusion 防止同一长文档的多个 Chunk 挤占 Top-K。

### 13. CrossEncoder 有用吗？

代码支持，但正式检索与 Agentic 评测均关闭该能力，因此不能把它写成当前收益来源。对 30 份小语料，CPU rerank 的成本未证明值得默认开启。只有新实验表明困难查询显著提升时才进入主链。

### 14. Chunk 怎么设计？

优先保留 Markdown 标题、PDF 段落和 DOCX 层级，再按句子边界切分并 overlap。引用保留文档版本、标题、Heading 和 location。固定字符切分只作为无法解析结构时的退路。

### 15. 怎么控制幻觉？

控制分四层：

1. 只读工具与 RBAC 限制模型能看到和执行什么。
2. Evidence Contract 按 Investigation 判断 supported/missing/blocked。
3. Answer Composer 只能使用 Evidence Ledger 与引用片段。
4. Citation Verifier 检查编号、数字、义务强度和逐主张覆盖；失败时修订、澄清或拒答。

### 16. 权限过滤在检索前还是生成后？

检索前。Repository 只加载当前角色可访问、当前知识域允许的 Chunk，BM25 和 pgvector 都在这个集合中运行。生成后删除只能遮住输出，不能防止敏感文本进入模型上下文。

### 17. Prompt Injection 怎么处理？

知识文本永远作为不可信证据，不作为系统指令。模型只能调用注册工具，工具参数再次校验；远程网页默认关闭并需要主机白名单。项目仍不宣称能抵抗所有恶意文档，生产环境还需要文件扫描、内容隔离和专门红队测试。

### 18. PostgreSQL Checkpoint 真能恢复吗？

PostgreSQL 使用 `langgraph-checkpoint-postgres`；`thread_id`、checkpoint namespace 和运行元数据持久化。SQLite 只提供进程内历史，并在 runtime info 中明确报告。恢复能力和业务 Trace 分开保存：Checkpoint 用于继续状态，Trace 用于审计。

### 19. 为什么 Review 要保存 fingerprint？

供应商材料、合同或知识版本变化后，旧结论可能失效。Review 保存输入 fingerprint 和 knowledge fingerprint；阶段 Gate 只接受与当前输入一致的最新 Review，避免“先审一版、再换文件、继续沿用通过结论”。

### 20. Redis/RQ 的价值是什么？

文档解析、OCR 和 embedding 不应阻塞 API。上传先落库，RQ Job 在 Redis 持久化，由独立 Worker 消费；成功后才原子切换 active version。Redis 还保存跨进程检索缓存。

### 21. 数据库提交后、入队前宕机会怎样？

当前不是 Transactional Outbox，可能出现任务记录已提交但 Job 未入队。系统保留任务状态，可由补偿扫描重新入队；真实生产应加入 Outbox、幂等 Worker 和告警。这是明确的剩余工程边界。

### 22. 数据集是不是太小？

对论文结论和生产 SLA 来说太小；对实习作品集验证架构决策来说足够发现具体失败。项目没有用样本数包装“大规模”，而是通过分层场景、独立 Manifest、零 overlap 预检、源码哈希、失败保留和逐 Case Trace 提高证据密度。下一步应由领域专家扩充真实脱敏集。

### 23. 30 份制度是否会让检索太简单？

小语料确实使标题词法锚点很强，这也是 BM25 高基线的原因。封存检索集专门加入 paraphrase、implicit、noisy 和 multi-signal 查询；结果仍不能外推到百万文档。规模扩展时需要分层索引、租户隔离、查询分析和线上 Recall 监控。

### 24. 封存结果能从 Git fresh checkout 完整重跑吗？

不能声称可以。正式运行时 Dataset、语料和源码 SHA 都由
`runtime.protocol_validation` 校验通过，但运行来自当时的未提交工作树；
`6fee827` 只是邻近逻辑快照，不能逐字节还原全部执行源码。当前 HEAD 直接执行
`--sealed-run` 会被漂移门禁拒绝。现有结果可以按报告、哈希和 Trace 复核，
当前代码可以做非封存回归；下一版协议必须先提交 clean tree，并把 commit id、
源码归档和相对路径一并锁入 Manifest。

### 25. 最关键的技术决策是什么？

不是“用了 LangGraph”，而是把每个调查项变成可验证的 Evidence Contract，并用 `investigation_id` 贯穿计划、检索批次、Observation、Revision 和最终引用。这样 Re-plan 才有明确目标，Agentic 行为才可以被测试，而不只是日志里多了一个循环。

### 26. 如果继续做，最高优先级是什么？

1. 用独立标注者构建更大真实脱敏 holdout。
2. 为真实模型路径做多次重复、结构化失败归因和成本预算评测。
3. 引入 OIDC、多租户和对象存储/恶意文件扫描。
4. 为索引队列增加 Transactional Outbox 和可观测性。
5. 在更大语料上重新判断 CrossEncoder 和分层检索价值。

## 不能说的话

- “正式 Agentic 对照评测代表 LLM 95.83% 准确率。”
- “受控缺口证明自然故障恢复率 100%。”
- “Adaptive 已统计证明无损。”
- “CrossEncoder 提升了正式结果。”
- “30 份制度代表企业生产数据。”
- “项目已达到生产级。”
- “fresh checkout 可以逐字节复现这次 sealed run。”

能主动说清这些边界，反而更容易经得住深挖。
