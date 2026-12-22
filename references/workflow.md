# v2 工作流：从研究判断到可核验交付

本页是 `SKILL.md` 的操作展开。适用对象是**市场/社会调查及其分析预测**；一般 Word 排版、非市场报告评审、通用预测不进入本流程。所有状态变化经 `mrp`（v2）完成，Agent 只写 `drafts/` 或项目外草稿。

## 1. 先判断入口，再恢复状态

| 用户起点 | 进入方式 | 首先做什么 |
|---|---|---|
| 只有主题/决策困惑 | `full-survey` 或 `design` | `mrp resume` 后围绕 purpose 的关键未知项澄清；不要直接发一整份长问卷 |
| 已有问卷/抽样稿，要落地或预调研 | `design` 或从 `full-survey` 接入 | 把已有内容整理为 v2 计划草稿；核查语义/路由/可执行性，已有材料回答的不重复问 |
| 已有真实数据 CSV/XLSX/SAV | `analyze`，需要报告则 `full-survey`/`analyze` | `mrp inspect --origin real`、`mrp track set --track analysis`，再定 data/method 门；不要求重做问卷 |
| 已有月度/季度序列做预测 | `forecast` | 明确目标、频率、步长、决策用途、外生情景；检查时间顺序/泄漏，确认 forecast 计划 |
| 暂无真实数据，想验证方法或走通管线 | `pipeline-test` 或对应模式 + 模拟演练 | 先说明没有真实证据、结果不能外推；用户同意后确认 simulation 计划，`mrp simulate` 生成带审计模拟数据，保持 `rehearsal` |
| 已有结果/报告草稿要评审或修补 | `review` 或对应模式 | 先登记/确认受管产物与有效快照；按风险修订与复核，不沿用旧版固定两轮仪式 |

恢复不是重开访谈：`mrp resume --dir <project>` 返回 `project/release/tracks/gates/interview/invalidated_artifacts/integrity_problems/stale_reviews/reviews/limitations/pending_transactions/lock/next_actions`。先处理待答未知项、未完成事务/失效产物与门 blockers，再继续。项目必须由 `mrp init --dir <project> --title "<标题>" [--mode full-survey] [--profile academic|professional]` 创建；v2 目标目录须不存在/为空，拒绝覆盖旧版项目。`mrp doctor` 先检查依赖与写权限。

项目唯一提交点是 `project.json`（`state-v2.schema.json`，`schema_version:"2.0"`）。运行目录形状：`inputs/IN-xxx/` 不可变输入、`drafts/` 不受信任草稿（不入 manifest）、`plans/PL-xxx-<type>-vN.json` 不可变计划版本、`artifacts/` 版本化产物、`deliverables/` 稳定交付路径（仅经事务替换并保留备份）、`reviews/`、`logs/events.jsonl`、`.mrp/tx/` 事务暂存。不要手工编辑这些受管位置。

## 2. 六门决策记录

顺序依赖固定为 `purpose → design → data → method → inference → release`；每门是决策，不是轮次。`mrp gate confirm --dir <project> --gate <gate> --decision-file <json>` 写入已确认记录，`mrp gate status --dir <project> [--gate <gate>]` 只读查看 `confirmed/valid/blockers` 与 `MACHINE_ENFORCEMENT` 矩阵。

- `purpose`：用途、研究问题、受众、总体/范围、停止条件。无上游；不得声明 `depends_on`。
- `design`：设计类型、总体/抽样框架、问卷/量表、抽样与现场方案；证据常引用已确认 questionnaire/sampling 计划。
- `data`：真实/模拟/分轨、当前分析轨数据、清洗缺失权重策略、质量/模拟计划。`mrp track set` 与计划确认要求对应门决策 active。
- `method`：分析/预测方法组合、前提、基线/区间/阶数、多重性仅披露；执行前运行时再次要求 method 门有效。
- `inference`：可支持/不可支持结论、外推边界、限制；报告/评审据此检查过度推断。
- `release`：发布画像/类别、限制处置、必交文档；`mrp finalize --decision <D-id>` 必须引用当前有效 release 决策。

决策 JSON 写入 `topic/decision/rationale`，可选 `evidence_refs/depends_on/confirmed_at/channel/supersedes`。运行时分配 `D-###` 并写确认结构；只有用户明确同意后才调用 `gate confirm`。用户批准事前方案，只覆盖展示过的方法、规格和规则等；执行后才形成的 `inference` 结论边界、具体限制及 `release` 须另行展示并取得新的明确同意，不能因“方案已批准”自动代写 `confirmed_by:"user"`。运行时记录只是代理声明，不验证真实同意。修改决定用新记录 `supersedes` 旧记录；发现越权不删改历史，停写、说明并追加更正，事后追认不倒签。带 `sha256` 的证据引用优先指向已登记 `artifact/input/plan`，运行时复验其当前哈希；不要给外部对象填一个无法在登记表中解析的哈希。有效性由运行时推导：开放阻塞未知项、记录缺失/空、无确认时间、上游门无效、证据哈希缺失/不符都会形成 blockers。

## 3. 关键未知项与访谈

当某个未知会改变决定或门时才登记：`mrp unknown open --dir <project> --gate <gate> --question "<问题>" --why "<会改变什么>" [--blocking|--non-blocking]`。同一项目同时只有一个 pending；同一门规范化重复问题被拒。

用户回答后用 `mrp unknown answer --id U-… --answer-summary "<非空忠实摘要>" [--satisfied-by <已有材料>] [--evidence <文件> …]` 关闭；已有材料可直接 `--satisfied-by`，无需再问用户。只有用户明确跳过才 `mrp unknown waive --id U-… --reason "<理由>"`。`resolved/waived` 或非阻塞项不卡门；`open` 阻塞项卡该门及依赖它的下游门。默认上限每门 8、总计 40 只是防失控；命中 `INTERVIEW_LIMIT_REACHED` 并置 `limit_hit`，运行时无自动扩限命令，应停止盘问由用户决定收束范围。详见 [socratic-collaboration.md](socratic-collaboration.md)。

## 4. 计划版本与确认

六类计划各对应一个 Schema：`questionnaire/sampling/simulation/quality/analysis/forecast`。提交前在 drafts 写 `schema_version:"2.0"` 的 JSON；Schema 要求 `status` 与 `confirmed_at` 字段，但**登记状态以 `mrp plan submit --dir <project> --type <type> --file <file>` 的结果为准**：校验通过后先记为 `proposed`，复制为 `plans/PL-xxx-<type>-vN.json`，同类型版本号递增。提交时同时做 Schema 校验、算法层字段审计/语义校验（问卷题型/路由/计分；预测门规则；分析方法字段；未知/被拒绝字段拒绝）。

`mrp plan confirm --dir <project> --plan PL-… --decision D-…`：计划须为 `proposed`、文件哈希未变、决策存在且属于管辖门、该门有效；确认写 `decision_id/decision_digest/confirmed_at`。管辖映射：questionnaire/sampling → design；simulation/quality → data；analysis/forecast → method。只有用户同意后才确认。`mrp plan list` 列出状态/版本/门。

执行命令只认已确认且未失效的 `PL-id`：`mrp quality/ simulate/ analyze/ forecast --plan PL-…`；`mrp render --kind questionnaire|sampling-fieldwork --input PL-…` 同样。修改已确认内容要提交新版本重新确认；旧计划文件不原地改。

## 5. 数据轨与执行

真实数据或外部数据登记 → 设轨 → （可选清洗）→ 分析/预测：

```text
mrp inspect --dir P --input data.csv --origin real
# 默认画像不含原始值预览；仅可信材料确需核对时才加 --include-value-previews（可能泄露 PII）
# 登记/确认 data 门决策 D-data（通常证据引用 IN-001）
mrp track set --dir P --track analysis --dataset IN-001 --decision D-data
mrp track status --dir P
```

`inspect` 复制为 `inputs/IN-xxx/`，登记哈希/origin，输出 `data_profile`+`data_dictionary`；画像默认不写每列原始样本值，只有显式 `--include-value-previews` 才包含每列前几个非空原始值并警告可能泄露 PII，仅用于可信材料；CSV 导出会对公式开头文本加前导 `'` 中和，原始输入文件不变。`simulated` 的外部文件无审计只能查看，`unknown` 不得入轨。`track set` 前运行时核验登记、磁盘哈希、行标记、来源与模拟审计；成功后派生 `tracks.mode` 与 `release_class`（analysis real→evidence，analysis simulated→rehearsal）。`rehearsal` 槽与 `analysis` 并存可形成 `separate_tracks`，但执行只读 analysis 轨。

模拟演练：`questionnaire`、`sampling` 计划先确认；写并确认 `simulation` 计划，明确 `purpose/planned_sample_size/coverage_ratio/minimum_runnable_n/minimum_runnable_basis/key_distributions/construct_profiles/technical_variables/missingness/text_policy/seed/output/separate_from_real:true`，引用已登记问卷/抽样计划路径。`mrp simulate --plan PL-sim` 校验两族比例、生成 `ceil(planned×coverage)` 行（少于最低可运行量拒绝），写逐行 `_data_origin="simulated"`、`_simulation_plan_sha256`，登记模拟输入、`simulation_audit`、`simulation_distributions`，设置 rehearsal 槽；若 analysis 空则同时填入 analysis，否则保留已有真实 analysis 为分轨。审计与报告均为 rehearsal。

清洗：确认 quality 计划 `input`（已登记父数据 path）、`operations[]`（`drop_duplicates/drop_missing/impute/range_to_missing/reverse_score/derive`）、`output`；`mrp quality --plan PL-q [--include-value-previews]` 产生新衍生输入与新 `data_profile/data_processing_log`，保留模拟标记列与累积 provenance 父链，使旧下游结果失效；模拟生成凭证 `simulation_audit` 仍绑定原始生成根输出，是衍生数据的历史来源证据，不随清洗被当作消费者撤销。衍生模拟输入经 `mrp track set --track analysis --dataset <衍生 IN-id>` 后可直接 `analyze`；校验逐层核验登记哈希、质量计划、来源与根模拟计划。后续分析计划应引用新衍生输入的登记路径。新质量画像同样默认不含样本值预览；只有显式 `--include-value-previews` 才把前几个非空样本值写入新画像，可能泄露敏感数据，仅用于可信材料。

`derive` 只接受受限的算术、比较和布尔语法（显式列名、受支持字面量与白名单运算；字符串只支持 `==`／`!=`）。函数调用、属性访问、下标或索引、链式比较及其他越界语法在求值前即以结构化输入错误拒绝并退出 2；它不是通用表达式求值入口，不得借派生绕过既定方法或安全边界。

质量 CSV 导出对可能被电子表格当作公式执行的文本单元格前加 ASCII 单引号 `'`，数值等非文本值保持原值和精度。带前缀的新衍生 CSV 本身就是登记的受管输入，所以后续重新读取并分析时，这些文本会继续带前导 `'`；这是有意中和而非逐字节无损往返，原始父文件仍保持原始内容。需要照原文核对时回看父输入，不能手改衍生文件去前缀后冒充原样产物。

方法执行：`mrp analyze --plan PL-a` / `mrp forecast --plan PL-f`。执行前重验已确认计划、method 门、输入登记/哈希/标记/审计/轨道；方法逐个执行，一个失败不拖垮其他。退出 0=succeeded；退出 4 包括已登记的 `partial`（`EXECUTION_PARTIAL`）与 `failed`（`ALL_METHODS_FAILED`/预测全失败），错误 `details` 含产物 id/路径/失败方法/披露。失败结果不得作为结论依据；部分结果必须进入报告与评审披露。详细方法见 [analysis-selection.md](analysis-selection.md)、[forecasting.md](forecasting.md)。

## 6. 失效传播与恢复

产物登记带 `inputs`、`depends_on`、`provenance`；上游变化（新数据/切轨/新计划结果/重渲染/模式切换/质量清洗）沿依赖图逆拓扑把下游标 `invalidated`，绑定到失效产物的评审 stale，`verified/finalized` 回退 `in_progress`。历史文件不删除，只退出当前有效集合。`mrp resume` 列出失效对象与根因，`mrp mode preview --to <mode>` 只读预演模式切换的交付物增减、将失效产物/评审、缺失目录；`mrp mode switch --to <mode> --decision <已确认 active purpose D-id>` 才真正切换并传播，不删历史、不自动改轨道或发布类别。

不要手工把 `invalidated/superseded/stale` 改回有效；按 `next_actions` 从源头重建/重确认/重审。运行事务失败原子回滚；`resume` 报告未完成事务与锁。恢复顺序：待答未知项/阻塞门 → 失效的输入/计划/产物 → 重新执行 → 重新组合报告与渲染 → 针对新快照复核 → 重跑布局验收。

## 7. 评审、报告与发布闭合

**风险调整评审**（详见 [reporting-review.md](reporting-review.md)）：`review submit` 绑定当前快照；有 `critical/major` 则 `changes_required`，无则 `passed`；有阻塞时 `review revise` 记录处置证据，`review recheck` 复核；新阻塞→`reopened`，不固定两轮。接受限制走 `review limitation-add` 得 `L-id`，`revise` 的 `accepted_limitation` 必须同时给 `reason/user_decision_id/limitation_id`。`review status` 只读重算 stale、阻塞、未披露限制。

**报告**：运行时把有效结果（`analysis_results`/`forecast_results`）转成 `report_model`；Agent 的 `narrative.md` 只能写 token，不手写数字。`report compose` 生成 `report_model`+`report_source`，`report check` 只读验收；失败按结构化错误修正叙述/spec/证据，不改运行产物。仅 partial/failed 情形按披露规则处理：只有 failed 结果不能组合；存在 partial 时报告必须显式呈现失败方法与限制，评审/发布评估是否可接受。

**DOCX 交付**：`render --kind research-design|questionnaire|sampling-fieldwork|report` 分四路生成；报告只从有效 `report_source` 渲染并复验模型/数字；模拟报告写 `deliverables/report-simulated.docx` 并标记。每个当前 primary DOCX 必须 `mrp layout-check --dir <project> --deliverable <AR-id 或受管路径>` 通过（退出 5 不合格仍登记失败报告；退出 6 缺依赖）；重渲染产生新哈希后旧报告失效。模式决定 primary 集合：full-survey 四类，design 前三类，analyze/forecast/review/pipeline-test 报告。

**定稿**：登记 release 决策或调用 `finalize` 前，先向用户展示当前主交付物、最终结论、仍有效的限制和残余未决项并取得针对性明确授权；事前方案批准或“做完交给我”不覆盖这一步。`mrp finalize --dir P --decision <当前有效 release D-id>` 重新计算完整性与 manifest、release blockers、布局报告绑定、评审主体快照/结论/阻塞/限制披露；如存在当前报告还重跑报告验收。通过则单事务 `release.status="finalized"` 并刷新 manifest；失败通常退出 5 且零变更。之后 `mrp validate --dir P` 复核闭合（应退出 0）；过程中检查用 `mrp resume`，不要用未闭合项目上的 `validate` 失败误判为状态损坏。定稿的 rehearsal 仍是 rehearsal。

## 8. 只在需要时读的参考

[problem-definition.md](problem-definition.md)、[research-design.md](research-design.md)、[data-collection.md](data-collection.md)、[measurement-questionnaire.md](measurement-questionnaire.md)、[sampling-estimation.md](sampling-estimation.md)、[fieldwork-quality.md](fieldwork-quality.md)、[data-quality.md](data-quality.md)、[analysis-selection.md](analysis-selection.md)、[forecasting.md](forecasting.md)、[reporting-review.md](reporting-review.md)、[ethics-integrity.md](ethics-integrity.md)、[socratic-collaboration.md](socratic-collaboration.md)。它们都是 v2 协议；早期开发记录不属于公开分发或运行时技能包，也不指导当前命令或状态。
