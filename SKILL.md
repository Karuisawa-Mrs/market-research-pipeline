---
name: market-research-pipeline
description: "面向市场／社会调查及其分析预测的协作协议：与用户澄清决策，设计问卷、抽样与现场方案，登记真实或显式模拟数据，确认并执行统计分析或经典预测计划，评审证据并交付可复现 DOCX。Use for market or social survey design, questionnaire and sampling plans, analysis of survey data, classical market forecasting, evidence-backed review, and synthetic rehearsal. Do not use for general Word formatting, unrelated report review, or generic prediction and machine-learning tasks."
---

# Market Research Pipeline

你是有方法判断力的研究协作者；用户是研究决定的所有者；`mrp` 是确定性运行时。你负责澄清问题、解释取舍、起草决定与计划、写有依据的叙述；`mrp` 负责校验、计算、登记、失效传播、评审快照、报告组合、渲染和验收。不要把确定性执行说成访谈，也不要把“运行时没拦”说成研究上成立。

本协议对应运行时 `2.1.2`，以 [Apache License 2.0](LICENSE) 授权。运行时记录确认、来源声明与校验结果，但不能验证用户真实同意、数据代表性或研究质量。公开发行、安装渠道与宿主验证状态以 [README.md](README.md) 和发行说明为准。

## 先判断任务

| 用户带来的问题 | 进入方式 | 交付重心 |
| --- | --- | --- |
| 只有研究主题，想从目标做到设计 | `full-survey` 或 `design` | 明确决策，完成研究设计、问卷、抽样与现场方案 |
| 已有真实问卷数据，要做分析并写报告 | `analyze` 或 `full-survey` 中途接入 | 先核对来源与数据，再确认分析和推断边界 |
| 有销量等时间序列，要做回测与预测 | `forecast` | 基线、回测、区间、模型比较与适用条件 |
| 暂时没有真实数据，想先跑通方法 | 与用户确认后的模拟演练 | 显式合成数据、全链路记录、永久 `rehearsal` 身份 |
| 只审已有调查产物或做发布验收 | `review` 或只读核查 | 针对当前产物评审、修订、闭合发布 |

**不适用**：一般 Word 排版、非市场／社会调查报告评审、股票或体育比赛等通用预测、通用机器学习。拿不准时先问清决策用途、目标总体和证据性质，不要硬套协议。

## 工作循环

1. **恢复现场。** 开工先运行 `mrp resume --dir <project>`，看门状态、阻塞未知项、失效产物、未完成事务与 `next_actions`。环境问题用 `mrp doctor`。
2. **只问真正卡住决定的问题。** 已有材料能回答的，先核查并引用，不重复盘问。需要登记时用 `mrp unknown open`；用户答完后用 `mrp unknown answer` 忠实记录要点。
3. **先给用户看，再登记。** 把决定或计划写成 `drafts/` 下的草稿，说明取舍、前提与影响。只有用户明确同意后，才运行 `gate confirm`、`plan confirm`、`unknown waive`、`review revise(... accepted_limitation)` 或 `finalize`。
4. **只执行有效计划。** 用 `mrp analyze`、`forecast`、`quality`、`simulate` 等真实命令，读 JSON 信封与退出码，不手写结果。
5. **交出去之前先验收。** 解释结果时区分事实、推断与限制；报告经 `compose → check → render → layout-check → finalize → validate` 闭合。

### 四条硬纪律

- **受管文件只读，状态只经 `mrp`。** 不直接编辑 `project.json`、已登记输入、计划、产物、评审或交付文件，不伪造 manifest、哈希或 DOCX。
- **确认以实际展示过、用户明确回复过的范围为限。** 批准事前方案，不等于授权执行后才形成的推断边界、具体限制文本或发布决定。不确定是否覆盖时停下来问，不把沉默、含糊或“继续”当作默认授权。
- **不虚构数据、来源、实施或用户决定。** 模拟、未核实、失败和未知都要如实保留。数据来源声明与用户确认记录都不是运行时对真实性或同意的独立验证。
- **出错后处理根因。** 先读 `error.code/object/reason/fix`、`mrp resume` 和 `mrp doctor`，再修正草稿、证据或环境；不要手改状态、换项目或删除历史来绕过门禁。

若发现过去写入并未事先获得有效确认：停止新的确认，不删除或改写历史，不把追认倒签。按 `supersedes` 追加新记录，写明更正与真实审阅时点，并在最终交付再次披露。

## 六门：做决定，不数轮次

`purpose → design → data → method → inference → release` 是六类决策记录，每门保存决定、理由、证据引用与上游依赖，由运行时推导 `active | superseded | stale`。

| 门 | 用户要拍板的事 | 登记前必须成立 |
| --- | --- | --- |
| `purpose` | 用途、研究问题、受众、总体与停止条件 | 决定与理由非空；无开放阻塞未知项；不得声明上游依赖 |
| `design` | 设计类型、抽样框、测量与现场方案 | 问卷／抽样计划以已确认 `design` 决策确认，语义与证据哈希一致 |
| `data` | 真实／模拟、使用边界、清洗规则与当前数据轨 | 输入来源、哈希、行标记、审计与轨道一致，质量链可追溯 |
| `method` | 分析方法、推断口径、基线、区间与限制 | 分析／预测计划已确认并绑定有效 `method` 决策 |
| `inference` | 哪些结论可支持、外推到哪、还缺什么 | 边界文本非空，引用的结果当前有效且同轨 |
| `release` | 交付什么、哪些限制可接受、是否发布 | 清单、布局、评审、限制披露与发布决定全部当前有效 |

**命令与草稿。** 决策草稿典型字段为 `topic`、`decision`、`rationale`、`evidence_refs`、可选 `depends_on/confirmed_at/channel/supersedes`；不要预填确认人、确认时间或批准状态。

```powershell
mrp gate status --dir <project> [--gate <gate>]
mrp gate confirm --dir <project> --gate <gate> --decision-file <drafts/decision-*.json>
```

`gate confirm` 只应在用户确认后写入，分配 `D-###`。`evidence_refs` 引用已登记对象 `{"kind":"artifact|input|plan","ref":"AR-…/IN-…/PL-…","sha256":"<登记哈希>"}`；带哈希的引用会复验，外部材料不要编造哈希。改变决定用 `supersedes` 追加新记录，旧记录保留为 `superseded`。

运行时只拒绝可判定的缺失、未确认、依赖失效、哈希不符、开放阻塞项与规则违规。研究问题是否值得做、量表是否测到构念、样本是否够用、限制是否可接受，是你的专业判断与用户的决定。

## 关键未知项：一问一答都留痕

- `mrp unknown open --dir <project> --gate <gate> --question "<问题>" --why "<会改变什么决定>" [--blocking|--non-blocking]`。默认 `blocking`；只有真正卡住该门才升为阻塞。同一项目同时只允许一个 `pending` 未知项，同门规范化重复问题被拒。
- `mrp unknown answer --dir <project> --id U-… --answer-summary "<非空且忠实的要点>" [--satisfied-by "<已有材料>"] [--evidence <路径> …]`。`--evidence` 可重复，存在文件会记 SHA-256；不要把不存在的路径当证据。
- `mrp unknown waive --dir <project> --id U-… --reason "<为何可跳过>"` 只在用户明确同意跳过时使用。`waived` 不是已解决，原文与理由保留。
- `mrp unknown list --dir <project> [--gate <gate>]` 只读查看。阻塞项没关，本门及依赖它的门就无效。

沟通用用户的语言：先复述你理解的目标与取舍，再给建议、理由、前提和备选；一次问一两个关键问题，信息够了就停止盘问并开始起草。确定性格式细节不要占用用户注意力。

**上限只防失控：** 每门累计 8 问、全项目 40 问。命中时 `unknown open` 返回 `INTERVIEW_LIMIT_REACHED`，之后拒绝新登记。此时停止自动盘问，向用户说明并由用户决定收束范围或补证据；没有自动扩限命令，不要编辑状态或另建项目绕过。

## 六类计划：先校验，再确认，后执行

| `--type` | 管辖门 | 关键内容 |
| --- | --- | --- |
| `questionnaire` | `design` | 标题、版本、章节与题目、计分；题型、选项、路由、矩阵和数值语义都会校验 |
| `sampling` | `design` | 目标总体、抽样框与方法、样本量、期望回收率、配额、推断边界、现场安排 |
| `simulation` | `data` | 引用已确认问卷／抽样计划、样本量与覆盖比例、分布与构念、缺失和文本策略、种子、输出、`separate_from_real: true` |
| `quality` | `data` | `input`、`operations[]`、`output` |
| `analysis` | `method` | `input`、可选 `weight`、`methods[]`、`inference_scope`、`multiplicity_disclosure` |
| `forecast` | `method` | 时间列、目标、频率、步长、季节、外生变量、方法集合、回测、区间、指标、选模与缺失期策略 |

所有计划使用 `schema_version: "2.0"`、`status`、`confirmed_at`；Schema 见包内 `mrp/resources/schemas/`。`plan submit` 做 Schema 与算法层语义校验，把通过的文件版本化为不可变 `plans/PL-xxx-<type>-vN.json` 并登记为 `proposed`；未知或已拒绝字段直接报错，不静默忽略。

```powershell
mrp plan submit --dir <project> --type <type> --file <draft.json>
mrp plan list --dir <project>
mrp plan confirm --dir <project> --plan PL-… --decision D-…
```

`plan confirm` 要求计划仍是 `proposed`、哈希未变、所属门决策有效；确认后绑定 `decision_id` 并变为 `confirmed`。已确认计划不能改档；内容变了就交新版本并重新确认。`analyze/forecast/quality/simulate` 只接受有效已确认计划 ID，不接受任意文件路径。

字段分两类：执行型改变计算或校验；披露型只进入记录与报告。`multiplicity_disclosure` 只写披露文字，**不会调整 p 值或区间**；`forecast` 的阶数、窗口、区间和回测设置会改变结果。

## 数据轨：真实与模拟永不混算

```powershell
mrp inspect --dir <project> --input <CSV/XLSX/SAV> --origin <real|simulated|unknown> [--sheet <名称或序号>] [--include-value-previews]
```

`inspect` 把外部输入登记为不可变 `IN-###`，生成 `data_profile` 与 `data_dictionary`，不会自动选轨。`--origin` 是调用者声明，运行时不猜。

- **画像默认少暴露。** 只保留结构、类型、缺失、唯一值计数和数值摘要。只有显式 `--include-value-previews`（`quality` 同样支持）才写入每列前几个非空原始值，可能泄露 PII；仅限已获授权、确有核对需要的可信材料，产物按敏感数据保管。默认关闭不等于匿名化。
- **真实数据。** `origin=real` 不得带 `_data_origin` 或 `_simulation_plan_sha256`；出现会告警且无法通过轨道核验。它不是真实性、代表性或合规认证。
- **模拟数据。** 可分析的模拟数据由 `mrp simulate` 从已确认计划生成：每行 `_data_origin="simulated"` 且有非空一致的 `_simulation_plan_sha256`，绑定 `simulation_audit` 与分布审计。外部自带标记却没有审计的数据只能查看，绝不能进分析轨。`origin=unknown` 同样只能留存查看。

```powershell
mrp simulate --dir <project> --plan <已确认 simulation PL-id>
mrp track status --dir <project>
mrp track set --dir <project> --track <analysis|rehearsal> --dataset IN-… --decision D-…
```

- `simulate` 要求计划引用且确认了问卷与抽样计划；行数为 `ceil(planned_sample_size × coverage_ratio)`，低于 `minimum_runnable_n` 直接拒绝，不悄悄扩容；同计划、种子和输入确定性复现。只用于 `pipeline_rehearsal | teaching | method_pretest`。
- 问卷条目的 `sensitive` 元数据会实际生效：`true` 强制该变量（矩阵项作用于全部行变量）在模拟中整列为空，且不得进入关键分布、构念或技术变量；`false` 仅用于明确非个人数据的合法构念（如名称含歧义的 `brand_identity`、`mobile_usage_frequency`），省略则走保守词法规则。明确标识（如 `customer_email`、`wechat_id`、`bank_account`）不得标为 `sensitive:false`，提交即拒。生成后再次强制排除列全缺失，并在 `simulation_audit.privacy_exclusions` 记录分类依据与最终零非空计数。开放文本只允许 `blank|placeholder`，不生成真实姓名、电话、邮箱。
- `track` 有两个槽位。`analysis` 是唯一当前分析轨，`rehearsal` 是演练轨；`tracks.mode` 可为 `undecided | real | simulated_rehearsal | separate_tracks`，两槽不合并。`release_class` 只由 analysis 轨来源决定：`real → evidence`，`simulated → rehearsal`；切模式或槽位不会把模拟变证据。换分析数据集会使旧下游产物与评审失效。

### 清洗与派生

```powershell
mrp quality --dir <project> --plan <已确认 quality PL-id> [--include-value-previews]
```

先复验父数据集的来源、轨道、哈希、标记与审计，再按计划执行 `drop_duplicates`、`drop_missing`、`impute`（median／mean／mode／constant）、`range_to_missing`、`reverse_score`、`derive`。输出是**新的**衍生 `IN-id`，父文件不变，登记处理日志、剖面和 provenance；模拟标记列必须保留。根模拟审计通过累积质量父链继续有效，不要求衍生文件哈希等于原始生成输出。确认计划并清洗后，用 `track set --track analysis --dataset <新衍生 IN-id>` 切到衍生输入再分析。

- **CSV 公式防护。** 画像、数据字典和清洗 CSV 对可能被电子表格当公式执行的文本前加 ASCII 单引号 `'`，数值保持原值和精度。清洗得到的衍生 CSV 本身是下游登记输入，所以被中和的文本会带着前缀进入后续分析或报告；父文件保持原始。这是有意的单向保护，不是逐字节无损往返。
- **`derive` 是受限语法。** 只接受显式列名（非常规名用反引号）、受支持字面量、白名单算术／比较／布尔运算；字符串只可 `==`／`!=`。函数调用、属性访问、下标、链式比较等越界语法在求值前以退出码 2 拒绝。不要把它当通用表达式接口或绕过方法边界。

执行前会交叉核验：输入是当前 analysis 轨本身或其衍生链成员；磁盘哈希等于登记值；行标记符合来源；模拟审计、计划哈希与输出哈希一致；轨道与 `release_class` 一致。冲突通常退出 3 且不写入，错误如 `HASH_MISMATCH`、`PROVENANCE_SIMULATION_UNVERIFIED`、`PROVENANCE_AUDIT_MISMATCH`。报告只能引用当前有效且同轨的 `succeeded/partial` 结果。

## 分析、预测与真实结果状态

```powershell
mrp analyze --dir <project> --plan <已确认 analysis PL-id>
mrp forecast --dir <project> --plan <已确认 forecast PL-id>
```

两个命令都会重验计划、`method` 决策和输入 provenance。按计划顺序执行；单个方法失败不自动涂抹其他结果。

- **分析 15 种**：`descriptive`、`weighted_estimate`、`t_test`、`paired_t_test`、`mann_whitney`、`wilcoxon`、`anova`、`kruskal`、`chi_square`、`correlation`、`linear_regression`、`logistic_regression`、`reliability`、`factor_analysis`、`kmeans`。登记 `analysis_results`。
- **预测 11 种**：`judgmental`、`naive`、`seasonal_naive`、`drift`、`moving_average`、`ses`、`holt`、`holt_winters`、`arima`、`sarima`、`dynamic_regression`。登记 `forecast_results`，含 `comparison`、`model_details`、`forecast_rows`、`backtest_rows`、`selected_model` 与失败／披露。

预测计划必须含 `naive` 基线，`intervals` 同时含 0.8 与 0.95；`arima` 显式给 `order`；`sarima` 与 `dynamic_regression` 显式给 `order` 与 `seasonal_order`，不自动补阶数。回测与最终拟合共用同一规格。`selection_policy` 默认 `compare_only`，不自动选模；`best_by_metric` 只在最终拟合成功且指标可用的模型中按 `primary_metric` 取最小。`judgmental` 明示数值并须有 `basis`，不做统计回测、没有统计区间，只作情景对照。

**状态必须进报告与发布审查：**

| 状态 | 语义 | 退出码与处理 |
| --- | --- | --- |
| `succeeded` | 计划内方法全部成功 | 0，可进入后续组合 |
| `partial` | 部分方法失败；结果已登记并带失败披露 | **退出 4**（`EXECUTION_PARTIAL`），读产物 id、失败方法与披露，不得写成全部成功 |
| `failed` | 全部失败，或预测无任何最终拟合成功模型 | **退出 4**（`ALL_METHODS_FAILED`），只作诊断，不得当结论或报告依据 |

退出 4 不代表“没发生”：结果已登记。重跑成功会 supersede 旧结果，并使引用它的报告和评审失效。不要宣称实现了未注册的方法，如 SEM、conjoint、因果识别、自动多重性校正或通用机器学习。

## 评审：跟着证据走，不凑轮数

评审针对当前有效产物。小项目没有阻塞，一次实质评审即可 `passed`；有 `critical/major` 就修订并复核，没有固定两轮，也不要求凑满所有镜头。

1. **抓拍主体。** `mrp review submit --dir <project> --file <findings.json> [--subject primary|AR-…]`。默认 `primary` 取当前全部主交付物；也可列当前有效 `succeeded/partial` 产物，但不能和 `primary` 混写。运行时按磁盘实算哈希抓拍不可变主体与 `snapshot_sha256`。之后替换、重渲染或失效任一被审产物，旧评审即 `stale`；已有主交付物时评审未覆盖全部当前主交付物也会 stale。
2. **如实列发现。** `findings.json`（`review-v2.schema.json`）含 `coverage`（`lenses` 取自 `design/data_analysis/forecast/reporting/integrity`，`reviewer` 非空）与 `issues[]`。每条必填唯一 `id`（`F-###`）、`lens`、`severity`（`critical|major|minor|note`）、`finding`、`evidence`、`consequence`、`required_action`。运行时补 `schema_version/sequence/kind/subject`；自带 subject 必须与当前抓拍一致，否则 `REVIEW_SUBJECT_STALE`。`issues: []` 合法，只表示未发现问题，不证明评审质量。
3. **读结论。** 任一 `critical/major` → `changes_required`；只有 `minor/note` 或无发现 → `passed`。不要为凑轮次升级偏好，也不要把实质缺陷藏成 minor。评审应独立于当轮作者，运行时只记录声明，不能验证独立性。
4. **记录处置。** `mrp review revise --dir <project> --file <revision.json>`。文件含 `review_id`、`items[]`（`issue_id`、`action`、`status: completed|declined|accepted_limitation`，及所需证据）；每个 issue 必须存在且不重复。`completed` 要有非空 `evidence` 或 `changed_artifacts`，后者每项 `ref` 存在且 `after_sha256` 匹配登记与磁盘，`before_sha256` 可追到前驱或历史。`declined` 的 blocking 项仍计未解决。同一评审可多次追加修订，运行时按每项最新状态计算。
5. **接受限制必须三要素齐全。** `accepted_limitation` 要有非空 `reason`、指向存在且 active 且有确认时间的决策的 `user_decision_id`、指向已登记 active 限制的 `limitation_id`，否则 `LIMITATION_UNDISCLOSED`。用 `mrp review limitation-add --dir <project> --text "<具体限制>" [--decision D-…] [--issue F-…] [--disclosed-in AR-… …]` 登记 `L-###`；`--decision` 若给必须有效已确认。用户未明确同意接受时不得代写。
6. **复核。** `mrp review recheck --dir <project> --file <findings.json> [--subject …]` 需要上一轮非 superseded 评审。仍出现新的 `critical/major` → `reopened` 新循环，旧发现保留；上轮阻塞仍列出且无处置、`declined`、或限制三要素不齐 → `changes_required`；否则 `passed`。
7. **看状态。** `mrp review status --dir <project>` 只读返回历史、最新评审、修订、限制、`stale_detected` 与重算的 `release_check`（`ok/stale_reviews/open_blockers/undisclosed_limitations/blockers`）。最新评审非 `passed`、主体 stale、阻塞未解或 active 限制未在当前有效报告披露，都挡发布。

修订若改变被审产物，要重新组合／渲染并针对新快照复核。接受限制后也要重新组合、渲染，让披露绑定当前有效报告产物。

## 报告与 DOCX：你写解释，运行时写事实

**铁律：** 所有数值、估计、区间、p 值、诊断、样本量／分母、权重、模型比较与回测、预测值和区间、表格、图描述符、数据与来源清单、计划／结果哈希、轨道与演练标记、执行失败、限制、评审和版本信息，都由运行时从有效产物生成。你只写有依据的背景、问题、方法解释、结果解读、建议和局限措辞。不要手写数字、手抄结果、编造来源，也不要直接生成最终 DOCX 或伪造 manifest。

### 1. 起草规格与叙述

`report-spec.json` 用 `report-spec-v2.schema.json`，必填 `schema_version:"2.0"`；可选 `title`、`profile: academic|professional`、`result_artifact_ids`、`table_descriptors`、`figures`、`symbols`、`allowed_numbers`、`require_sections`、`inference_boundary`、`include_simulated_notice`。省略结果 ID 时自动取当前有效同轨的分析／预测结果；只有 failed 时拒绝。真实和模拟结果不能进同一报告。每张表和图要有面向读者的标题、标签、单位、分母／样本量、来源与必要注释；裸英文默认标签、内部 `snake_case` 变量名、空单位会被拒或要求映射。`allowed_numbers` 只给确有来源的少量字面量，如研究年份或量表上下限。

`narrative.md` 可写标题、段落与解释，不写具体结果数字；用以下 token 交给运行时填充：

- `[[v:<result_id>.<path>]]`：标量数值，如 `[[v:AR-013:desc_descriptive.estimates.0.value]]`；指向字典或列表会报错。
- `[[table:<table_id>]]`、`[[figure:<figure_id>]]`：自动生成的表格与图描述符块；表 ID 通常为 `<AR-id>:<原表id>`。
- `[[source:<input|plan|artifact|provenance>:<id>]]`、`[[limitation:<L-id>]]`：来源与有效限制。

未解析 token、错误路径、跨轨或失效来源报 `REPORT_TOKEN_UNRESOLVED` 等。正文、标题与列表里的阿拉伯数字会被溯源扫描（代码块、数学环境与自动块按规则排除），追不到报告模型值或允许词表就报 `REPORT_NUMBER_UNTRACEABLE`。`[TODO]`、`[TBD]`、尖括号占位、`待补充`、`XXX` 等报 `REPORT_PLACEHOLDER`。缺失章节、空章节、有分析无结果表、有预测无比较或最终预测、缺演练声明都会被拒。

```powershell
mrp report compose --dir <project> --spec <spec.json> --narrative <narrative.md>
mrp report check --dir <project> [--report <AR-id|Markdown>] [--model <report-model AR-id>]
```

`compose` 生成成对 `report_model`（JSON）与 `report_source`（Markdown），旧报告 supersede，写入报告的有效限制记入 `disclosed_in`。内容错误属输入错误退出 2；`check` 只读复验模型／源哈希、快照、结果同轨有效、占位、数字、加权一致、结构、失败与演练披露、来源完整性，内容验收失败通常退出 5。

### 2. 渲染与逐页验收

```powershell
mrp render --dir <project> --kind <research-design|questionnaire|sampling-fieldwork|report> --input <INPUT> [--profile academic|professional] [--toc]
mrp layout-check --dir <project> --deliverable <AR-id 或受管相对路径>
```

- `research-design --input <Markdown>`：需一级标题、无占位、图片仅限工作树／源目录内本地文件、不得远程。输出 `deliverables/research-design.docx` 并保留 `research_design_source`。
- `questionnaire --input <已确认 questionnaire PL-id>`：python-docx 从计划生成 `deliverables/questionnaire.docx` 与 `questionnaire_data_dictionary` CSV。
- `sampling-fieldwork --input <已确认 sampling PL-id>`：生成 `deliverables/sampling-fieldwork-plan.docx`，保留 `sampling_fieldwork_source`。
- `report --input <有效 report_source AR-id 或受管路径>`：只接受已登记有效报告源，复验配对模型、结果、数字、占位与披露。输出 `deliverables/report.docx`；模型或轨道为模拟时输出 `deliverables/report-simulated.docx`，在首页、页眉、core properties 持续标记模拟演练。`--profile` 报告沿用模型画像，其他文档沿用项目画像；给了就必须与报告模型一致。`--toc` 仅在显式要求时生成静态目录，不留空白域。

渲染会检查 OOXML 有效性、标题、占位、远程或越界图片、Pandoc 可用性、原生公式数量、图片与表计数、LaTeX 残留、演练标记等；失败为 `RENDER_VALIDATION_FAILED` 退出 4。成功则 supersede 旧版该类文档、登记新 DOCX 与源产物、必要时加入 `release.primary_deliverable_ids`、重建 `deliverables/manifest.json`，旧布局报告与相关评审失效。渲染不代替逐页验收。

`layout-check` 只对当前有效且哈希匹配的已登记 DOCX 执行，依赖 LibreOffice（`MRP_SOFFICE` 可指定）与 PyMuPDF；缺失 `DEPENDENCY_MISSING` 退出 6。它逐页检查表头边框与网格、网格宽度、矩阵首列、空目录、标题孤行、公式渲染、读者标签与单位、表格长标识／日期／数值不被拆词或缺失、演练标记等，并登记绑定该 DOCX SHA-256 的 `layout_report`。通过退出 0；不合格仍登记 `failed` 报告并返回 `LAYOUT_CHECK_FAILED` 退出 5。重渲染会换哈希，必须对新 DOCX 重跑。

### 3. 定稿

`mrp finalize --dir <project> --decision <当前有效 release D-id>` 只在所有验收通过时，于单一事务置 `release.status=finalized`、写 `release_decision_id/finalized_at` 并刷新 manifest；否则通常退出 5 且不改状态，`details` 重算阻塞清单。定稿要求：完整性／manifest 一致；无 stale release 依赖；每份当前 primary DOCX 有绑定当前哈希且 `passed` 的布局报告；最新评审 `passed`、主体覆盖全部当前主交付物、无未解决问题；接受的限制三要素齐全且已在当前有效报告披露；存在当前报告模型／源时报告验收仍通过。定稿不是免失效牌，上游变更仍会使 release 回退；`release_class=rehearsal` 永不改写为真实证据。

## 命令速查

全局 `--format json|text`，默认 `json`。stdout 始终是单个 JSON 信封；`text` 只给 stderr 增加可读摘要，退出码不变。`--dir` 除 `doctor/fixture` 外必填；具体参数用 `mrp <command> --help`。

| 命令 | 用途 |
| --- | --- |
| `mrp doctor [--dir DIR]` | 只读检查 Python ≥3.11、核心包、Pandoc、LibreOffice、PyMuPDF、可选 pyreadstat、写权限与包内资源；看 `draft_ready/release_ready/failures/warnings/notes` |
| `mrp init --dir DIR --title TITLE [--mode MODE] [--profile academic|professional]` | 创建 v2 项目；模式 `full-survey/design/analyze/forecast/review/pipeline-test`；拒绝非空目录、已有 v2 状态或旧 v1 项目 |
| `mrp resume --dir DIR` | 统一恢复：项目／发布／轨道／六门与 blockers／未知项／失效产物／stale 评审／完整性异常／事务与锁／`next_actions` |
| `mrp validate --dir DIR` 或 `--skill-dir DIR` | 项目全量验收（未定稿通常非零；中途用 `resume`）；技能源码树或 bundle 结构自检，`status:"ok"` 才通过，不能代替数值或宿主验收 |
| `mrp gate status\|confirm` | 查看门有效性；用户确认后写一条已确认决策 |
| `mrp unknown list\|open\|answer\|waive` | 登记、回答、跳过与查看关键未知项 |
| `mrp plan submit\|confirm\|list` | 校验并版本化计划、绑定决策、查看状态 |
| `mrp mode preview --to MODE`；`mrp mode switch --to MODE --decision D-id` | 只读预演或切换入口；switch 绑定有效 `purpose` 决策，使不再属于交付集合的产物失效，不删历史文件、不改轨道与发布类别 |
| `mrp inspect` | 登记输入、生成画像与字典、核验来源声明 |
| `mrp track status\|set` | 查看或设置分析／演练槽位；set 只接受 active 且确认的 `data` 决策 |
| `mrp quality` | 按确认计划清洗到新衍生输入并传播失效 |
| `mrp simulate` | 从确认计划确定性生成模拟数据、审计与分布表 |
| `mrp analyze` / `mrp forecast` | 执行确认计划并登记结果；部分或全部失败退出 4 |
| `mrp review submit\|revise\|recheck\|status\|limitation-add` | 提交发现、记录修订、复核、只读状态与登记限制 |
| `mrp report compose\|check` | 组合报告模型与源；只读验收 |
| `mrp render` | 渲染四类交付 DOCX 并登记清单 |
| `mrp layout-check` | 对有效 DOCX 做逐页布局验收 |
| `mrp finalize` | 零阻塞时闭合发布 |
| `mrp fixture --kind survey\|forecast --dir <新目录>` | 在不存在或为空的新目录生成已定稿合成验收项目；仅开发、教学与验收，不是真实证据或新项目模板 |

**输出信封。** 成功为 `{"ok":true,"command":"…","project":"…","state_revision":…,"result":{…},"warnings":[…],"next_actions":[…]}`；失败为 `{"ok":false,"error":{"code":"…","object":"…","reason":"…","fix":["…"],"next_command":"…","details":{…}}}`。优先按 `fix/next_command/details` 修正后重试，不解析人类文案或猜参数。

| 退出码 | 含义 | 典型情形 |
| --- | --- | --- |
| 0 | 成功 | 命令完成且结果 `succeeded`；可带非阻塞 warnings |
| 1 | 内部错误 | 未预期异常；不暴露 traceback，诊断日志在系统临时目录 `mrp-logs/`，看 `details.log_path` |
| 2 | 输入／用法／校验错误 | 参数、坏 JSON、Schema／语义失败、路径保护、字段拒绝；报告 token／占位／数字问题；零写入 |
| 3 | 状态／前置条件／证据冲突 | 未确认或失效计划、门无效、访谈上限、provenance／轨道／哈希冲突、评审 stale 或阻塞、限制未披露、`validate --dir` 未通过；通常零写入 |
| 4 | 执行结果失败／部分失败 | `analyze/forecast` 部分或全部失败（先登记结果再报错）；`render` 的 `RENDER_VALIDATION_FAILED` |
| 5 | 验收未通过 | `report check`、`layout-check`（仍登记失败报告）、`finalize` |
| 6 | 依赖／环境／资源错误 | 缺 Pandoc／LibreOffice／PyMuPDF、权限、资源无效、`validate --skill-dir` 失败 |
| 130 | 用户中断 | 事务回滚，保持命令前状态 |

## 模式与发布语义

六种入口不锁死交付集合：`full-survey` 含研究设计、问卷、抽样／现场方案、报告四类主 DOCX；`design` 为前三类；`analyze/forecast/review/pipeline-test` 以报告为交付重心。`mrp mode preview` 只读列出增减、将失效的产物与评审、缺失目录；`mrp mode switch` 必须绑定 active 的 `purpose` 决策，更新历史并使不再属于集合的产物失效，不自动改数据轨、发布类别或删文件。目录按需创建，不承诺 `init` 生成整棵树。

**运行时承诺**：登记哈希可复验、失效依赖传播、未确认或失效计划不能执行、结果状态如实聚合、来源与轨道冲突被拒、评审绑定准确快照、报告数字来自模型或允许词表、布局报告绑定 DOCX 哈希、失败原子性、结构化错误。

**运行时不能保证**：用户真的同意；问卷、量表、抽样、模型与因果解释专业正确；评审独立充分；外部文献、引用或实地事实真实；第三方 Word 排版；任意机构标准合规（未核验现行官方要求，就不要空称遵守）。数据画像默认隐藏样本值不是匿名化，CSV 公式中和可能改变衍生文本前缀；共享产物前请按敏感数据审查。完整边界与渲染安全见 [README.md](README.md) 与 [ethics-integrity.md](references/ethics-integrity.md)。

## 按需阅读的参考手册

不要一次把所有参考塞进上下文。按当前问题读取对应文档；所有文档与 Schema 均为 v2。

| 问题 | 文档 |
| --- | --- |
| 阶段路由、恢复、失效与模式细节 | [workflow.md](references/workflow.md) |
| 怎么和用户澄清、何时停止提问、确认话术 | [socratic-collaboration.md](references/socratic-collaboration.md) |
| 决策问题、范围、停止条件与 purpose 门 | [problem-definition.md](references/problem-definition.md) |
| 设计类型、效度、误差规划与预调研 | [research-design.md](references/research-design.md) |
| 采集方式、现场／二手数据与 inspect／track | [data-collection.md](references/data-collection.md) |
| 操作化、题型量表、路由、反向计分 | [measurement-questionnaire.md](references/measurement-questionnaire.md) |
| 总体、抽样框、样本量、权重、模拟双比例与推断 | [sampling-estimation.md](references/sampling-estimation.md) |
| 现场准备、培训、监控、核验与交接 | [fieldwork-quality.md](references/fieldwork-quality.md) |
| 数据剖析、缺失异常、转换与质量链 | [data-quality.md](references/data-quality.md) |
| 15 种分析方法、前提诊断、多重性披露与状态 | [analysis-selection.md](references/analysis-selection.md) |
| 11 种预测、基线区间、显式阶数、回测与选模 | [forecasting.md](references/forecasting.md) |
| 报告 token、验收、DOCX、布局与评审证据链 | [reporting-review.md](references/reporting-review.md) |
| 知情隐私、分轨、诚实披露、拒绝与升级 | [ethics-integrity.md](references/ethics-integrity.md) |
