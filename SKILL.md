---
name: market-research-pipeline
description: "市场调查、社会调查及其分析预测的 v2 协作协议。用于把市场/社会调查的研究目标、问卷测量、抽样与 fieldwork、真实或独立模拟数据、数据质量、统计分析与经典预测，组织为六门决策记录、可核验的数据轨、风险调整的评审证据链和可复现的 DOCX 交付。Use for market or social survey research, questionnaire or sampling design, survey data analysis, classical market forecasting, simulation rehearsal, evidence-backed review, and reproducible survey deliverables. Do not use for general Word typesetting, reviewing non-market reports, or generic prediction tasks."
---

# Market Research Pipeline（v2 协议）

本 skill 是**市场/社会调查及其分析预测**的协作协议。你负责研究判断、与用户对话、起草计划和有依据的解释；`mrp`（v2 运行时）负责校验、计算、登记、失效传播、评审快照、报告组合、渲染与布局验收。不要把自己当自动研究系统，也不要把确定性执行伪装成访谈。

> 当前公开版本为 **v2.1.2**，运行时与发行元数据版本均为 `2.1.2`，以 [Apache License 2.0](LICENSE) 授权。运行时记录确认、来源声明和校验结果，但不能验证用户真实同意、数据代表性或研究质量；公开范围、安装渠道与各宿主验证状态以 [README.md](README.md) 和发行说明为准。不得把合成演练、机器校验或目标宿主指南表述为真实证据、独立认证或已验证的宿主兼容性。

## 1. 何时触发、何时不触发

**触发（恰好三类正例）**

1. **市场/社会调查设计**：例如「我想研究本市中小制造企业对数字化工具的使用与障碍，帮我从研究目标做到问卷、抽样和实施方案」。进入设计链，设计门、问卷/抽样计划与对应 DOCX 是交付核心。
2. **调查数据分析预测**：例如「这是 420 份已回收的企业问卷 CSV，请先检查数据、和我确认清洗规则，再做描述统计、信效度、回归与分组，并交付有来源的报告」。从已有数据中途接入，先登记输入、定轨、确认计划再执行。
3. **市场调查中的预测或演练**：例如「用过去 48 个月销量做滚动回测和未来 6 个月情景预测」或「暂时没有真实数据，我想用明示的模拟数据把问卷→分析→评审→报告管线跑通」。预测必须服务市场/经营决策；模拟必须保持 rehearsal 身份。

**不触发（恰好两类反例）**

1. **一般 Word/排版任务**：例如「把这段文字排成漂亮的 Word」「四份文档统一字体字号、表格美化」。这不是调查方法任务；若用户只要排版，不启动本 skill，也不要用本运行时冒充通用排版器。调查交付已由本协议登记时，排版问题才通过受管 `render` / `layout-check` 处理。
2. **非市场报告评审或通用预测**：例如「帮我审一份软件架构设计文档」或「预测下周股市/某体育比赛冠军」。非市场/社会调查报告不属于本协议；没有调查证据链、仅要求跑一个通用时间序列或分类模型的任务也不属于。本运行时只执行已确认计划中的调查统计与经典预测方法，不是通用机器学习/预测平台。

边界拿不准时，先向用户确认决策用途、目标总体和证据性质；不要把一般写作或通用预测硬套成调查项目。

## 2. 三层分工与不可越过的边界

- **Agent 编排层（你）**：澄清目标、识别关键未知项、判断研究设计是否可辩护、起草决策/计划/叙述、解释结果、做实质评审。你可以在项目 `drafts/` 或项目外写草稿文件；只有经 `mrp` 命令校验后才进入受管区。
- **确定性执行器（`mrp`）**：Schema 与语义校验、门有效性推导、版本与哈希、事务提交、provenance 核验、失效传播、结果登记、评审快照阻塞重算、报告模型/token/数字溯源、DOCX 渲染与逐页验收。它不提问、不调用 LLM、不访问网络、不判断研究品质。
- **独立算法库**：只做统计、问卷语义、模拟与预测计算；结果由引擎登记为受管产物。

**硬纪律**

1. 不直接编辑项目状态文件、已登记输入、已登记计划、受管产物、评审文件或交付文件；所有状态变化只经 `mrp`。不要手写结果数字、表格、预测值或 DOCX 来绕过运行时。
2. 用户尚未明确同意时，不调用 `mrp gate confirm`、`mrp plan confirm`、`mrp unknown answer/waive`、`mrp review revise(... accepted_limitation)`、`mrp finalize` 等代表确认/接受的写入。运行时**不能核验你确实问过用户**；`confirmation.confirmed_by:"user"` 只是你声明已获同意的记录，不是系统验证。把「记录了确认」说成「运行时验证了用户同意」是不诚实的。
   - **确认范围以实际展示过的内容为限。** 用户批准事前方案，只覆盖方案里展示的方法、规格、评价规则及其登记；不等于预先同意执行后才形成的 `inference` 结论边界、具体限制文本或 `release`。需要这些确认时，展示实际结果、拟登记的决定/限制全文要点，并标明哪些只是事实披露、哪些是在替用户接受限制；取得针对该版本的新的明确回复后才写入。
   - **写入前自检。** 问自己：用户最近一条明确回复是什么？它对应哪份我实际展示过的草稿或结果？若只是「方案可以，去执行」而当前要写的是执行后边界/发布，或不确定是否覆盖，停下来问，不解释为默认授权。批准方案后的自动登记只适用于方案中已明示的受管对象和字段。
   - **越权后的处置。** 立即停止新的确认，说明哪些记录没有事先授权；不删除、不改写历史或把事后追认倒签为事先同意。按运行时支持的方式追加带 `supersedes` 的新记录，保留旧记录并写明更正与真实审阅时点，并在最终交付再次披露。
3. 已有真实材料能满足的门/未知项，先核查并引用，不重复盘问；不要把访谈变成固定轮次或为了凑数而提问。
4. 数据来源、调研实施、引用与结果必须可核验；未知就写未知，不把模拟写成真实发现，不虚构访谈、现场实施或文献。

## 3. 六门：决策记录，不是六轮访谈

六门是 `purpose → design → data → method → inference → release` 六类**决策记录**。每门保存：决定 `decision`、理由 `rationale`、证据引用 `evidence_refs`（可带哈希）、上游依赖、用户确认时间、状态 `active | superseded | stale`。门是否有效由运行时从这些记录推导，不存在第二份手工状态。

| 门 | 要拍板的决定 | 运行时机器强制（拒绝什么） | 仍由你判断并解释 |
|---|---|---|---|
| `purpose` 目标范围 | 用途、研究问题、受众、总体/范围、停止条件 | 决策/理由非空、确认时间存在、无 open 阻塞未知项、无失效上游 | 问题是否清晰、范围资源是否匹配、停止条件是否合理 |
| `design` 抽样测量 | 设计类型、总体/框架、问卷/量表、抽样与现场方案 | 问卷/抽样计划须先以已确认的 `design` 决策确认；语义校验与证据哈希一致 | 题目措辞、内容效度、路由合理性、抽样可辩护性 |
| `data` 数据与处理 | 真实/模拟/分轨、清洗缺失权重、当前数据轨 | 计划须绑定有效 `data` 决策；数据登记/哈希/行标记/审计/轨道一致；质量链保留 | 清洗是否合理、缺失机制与异常值处理是否符合情境 |
| `method` 分析预测 | 方法集合与理由、前提、基线、区间、多重性披露 | 计划 confirmed 且绑定 `method` 决策；预测须含 naive、80%/95% 区间、显式阶数；字段审计不静默忽略 | 方法是否最小充分、前提是否成立、多重比较如何处理 |
| `inference` 推断边界 | 可支持/不可支持结论、外推范围、限制 | 推断边界文本非空、结果引用当前有效，报告模型继承轨道/边界 | 论证是否过度、因果表述是否克制、限制是否诚实完整 |
| `release` 发布 | 发布画像、发布类别、限制处置、必交文档 | `finalize` 重算：完整性与 manifest、当前主交付物布局报告、最新评审快照与阻塞项、accepted_limitation 三要素、有效限制披露、release 决策 id 当前有效 | 品质是否达到标准、评审是否实质、是否建议发布 |

**写入方式**

- `mrp gate confirm --dir <project> --gate <门> --decision-file <drafts/decision-*.json>` 追加一条已确认记录，运行时分配 `D-###`。决策草稿典型字段：`topic`、`decision`、`rationale`、`evidence_refs`、可选 `depends_on`、`confirmed_at`、`channel`、`supersedes`。`decision` 与 `rationale` 非空；`purpose` 不得声明 `depends_on`；其他门省略 `depends_on` 时运行时自动取上游 active 记录（也可显式引用已登记 upstream id）。
- `evidence_refs` 用于把门绑定到事实：优先引用已登记对象 `{"kind":"artifact|input|plan","ref":"AR-…/IN-…/PL-…","sha256":"<登记哈希>"}`。运行时按登记的当前哈希复验带 `sha256` 的引用；哈希丢失/不匹配会阻塞该门。外部/未知对象若填不可解析的 `sha256` 会被判缺失，因此外部材料只作为无哈希的背景说明或先落成受管产物，不要伪造哈希。无 `sha256` 的条目不做哈希核验，不能当作机器已验证的证据。
- 改变既有决定时提交新记录并用 `supersedes` 指向旧记录，旧记录保留为 `superseded`；不要原地改历史。`mrp gate status --dir <project> [--gate <门>]` 只读查看各门 `confirmed/valid/blockers` 与决策摘要；`mrp resume` 是跨会话恢复入口。

**自主判断边界**：执行器只拒绝记录缺失、未确认、依赖失效、哈希不一致、开放阻塞未知项、规则可判定的违规。研究问题值不值得做、量表是否测到了构念、样本是否足以支撑结论、限制是否可接受，这些是你的专业判断与用户决策，不要假装运行时替你背书。反过来，也不要因为「运行时没拦」就绕过方法前提。

## 4. 关键未知项访谈：无固定轮次

推进判据只有一条：**该门的决定是否仍被开放的阻塞未知项卡住**。没有「每层几轮」「每问几层」「每五轮健康检查」之类机械规则。

- `mrp resume --dir <project>` 先恢复：门状态/blockers、待答未知项、已解决问题与摘要、失效产物、stale 评审、未完成事务与建议下一步。
- 只登记真正会改变决定/门的**关键未知项**：`mrp unknown open --dir <project> --gate <门> --question "<问题>" --why "<会改变哪个决定或门>" [--blocking|--non-blocking]`。默认 `blocking`；`--non-blocking` 用于值得记录但不阻断门的澄清。空问题/空 why 被拒；同一门内规范化后重复的问题被拒；同一项目同时只允许一个 `pending` 未知项。
- 已有材料能回答的，不重复问用户：用 `mrp unknown answer --dir <project> --id U-… --answer-summary "<非空要点>" --satisfied-by "<已有材料路径或标识>" [--evidence <路径> …]` 关闭并留存。`--evidence` 可重复，文件存在时记录其 SHA-256；不要把不存在文件的路径当证据。
- 用户实际回答后，用 `mrp unknown answer … --answer-summary "<用户回答的忠实要点>"` 写入并关闭；空摘要被拒，不推进任何门。
- 只有用户**明确表示跳过**时才 `mrp unknown waive --dir <project> --id U-… --reason "<为何可跳过>"`；状态为 `waived`，问题原文与理由保留，它不是「已解决」。
- `mrp unknown list --dir <project> [--gate <门>]` 只读查看。`open` 的阻塞项会使该门无效并阻塞下游依赖门；`resolved/waived` 或 `non-blocking` 不会阻断。

**沟通纪律（Agent 协议，不是轮次计数）**：用用户的语言；先复述你理解的目标/取舍，再给专业建议、理由、前提与替代方案；一次问一至两个真正聚焦的问题，避免审问式问卷；用户提供足够信息即停止提问并起草决定/计划。确定性执行细节（字段格式、哈希）不要拿来消耗用户决策注意力。

**上限只作失控保护**：默认每门累计 8 问、整个项目 40 问（按已登记提问数计）。达到上限时 `unknown open` 返回 `INTERVIEW_LIMIT_REACHED`、置 `limit_hit=true`，之后拒绝新的登记；`resume/unknown list` 报告命中。上限不是「完成」，也不代表该门可以确认。当前运行时没有自动扩限命令；命中后应停止自动盘问，向用户说明现状并由用户决定收束范围/改走其他证据；不要自行编辑状态或新建项目绕过。

## 5. 计划：提交校验、版本化、绑定门决策

计划草稿写在 `drafts/` 或项目外，类型只有六种，各由固定门管辖：

| `--type` | 管辖门 | v2 Schema（包内 `mrp/resources/schemas/`） | 关键内容 |
|---|---|---|---|
| `questionnaire` | `design` | `questionnaire-plan-v2.schema.json` | `title`、`version`、`sections[].items[]`、`scoring[]`；六种题型、选项/路由/矩阵/数值语义校验 |
| `sampling` | `design` | `sampling-plan-v2.schema.json` | 目标总体、抽样框/方法、计划样本量、期望回收率、分层配额、推断边界、fieldwork 安排 |
| `simulation` | `data` | `simulation-plan-v2.schema.json` | 目的、引用已确认问卷/抽样计划、样本量/覆盖比例/最低可运行量、关键分布、构念/技术变量、缺失、文本策略、种子、输出、`separate_from_real: true` |
| `quality` | `data` | `quality-plan-v2.schema.json` | `input`、`operations[]`（6 种操作）、`output` |
| `analysis` | `method` | `analysis-plan-v2.schema.json` | `input`、`weight`、`methods[]`、`inference_scope`、`multiplicity_disclosure` |
| `forecast` | `method` | `forecast-plan-v2.schema.json` | 时间列/目标/频率/步长/季节/外生变量、`methods[]`、滚动回测、区间、指标、选模策略、缺失期策略 |

- 所有计划需 `schema_version: "2.0"`、`status` 与 `confirmed_at`（Schema 要求）；提交后登记为 `proposed`，真正的执行确认由 `mrp plan confirm` 完成。`mrp plan submit --dir <project> --type <type> --file <draft.json>` 先做 Schema + 算法层语义/字段审计，再复制为不可变版本 `plans/PL-xxx-<type>-vN.json`，拒绝未知字段与被拒绝字段，不静默忽略。输出 `PL-id`、版本、路径、哈希、管辖门与字段审计。
- `mrp plan confirm --dir <project> --plan PL-… --decision D-…` 要求计划属于该 type、仍是 `proposed`、文件哈希未变、决策属于管辖门且该门当前有效；绑定 `decision_id` 与决策摘要后状态变 `confirmed`。已确认/已失效计划不能改档；修改内容只能提交新版本并重新确认。
- `mrp plan list --dir <project>` 查看计划状态。`quality/simulate/analyze/forecast` 只接受已确认且未被修改且绑定决策仍有效的计划 id，不接受任意文件路径。
- 计划字段分为执行型（改变计算/校验）与披露型（只进入记录/报告，不改变数字）；未知字段拒绝。`analysis` 的旧字段 `multiplicity` 直接被拒；`multiplicity_disclosure` 只接受非空说明文字，**不调整 p 值/区间**，不是多重性校正执行器。`forecast` 的 `basis` 等为披露，阶数/窗口/区间/回测设置才改变结果。

## 6. 数据轨：真实与模拟永不混算

`mrp inspect --dir <project> --input <CSV/XLSX/SAV> --origin <real|simulated|unknown> [--sheet <名称或序号>] [--include-value-previews]`：

- 必须由调用者声明来源，运行时不猜。外部文件复制到 `inputs/IN-xxx/` 并登记新 `IN-id`、SHA-256、字节数、origin；已位于受管 `inputs/` 的文件按既有路径登记。输入登记后不可变。生成 `data_profile`（JSON）与 `data_dictionary`（CSV）产物。画像默认只保留结构、类型、缺失、唯一值计数与数值摘要，不写入每列的原始样本值（`value_previews_included=false`、`value_preview_policy="withheld_by_default"`）。只有显式传入 `--include-value-previews` 才把每列前几个非空原始值写入画像与命令输出（`sample_values`），并在 warnings 中提示可能含敏感数据；原始值可能泄露 PII，只应在获授权且确有必要时用于可信材料，相关产物按敏感数据保护。`data_dictionary` 等 CSV 导出会对可能被电子表格读作公式的文本单元格前加单个 ASCII 单引号 `'` 中和，数值等非文本值不改；原始输入文件不被改写。
- `origin=real`：数据不得出现模拟标记列 `_data_origin` / `_simulation_plan_sha256`；出现会告警且不能通过轨道核验。`origin=unknown` 只能留存查看，不能进入任何分析/演练轨。
- `origin=simulated`：运行时检查行级标记（每行 `_data_origin == "simulated"` 且 `_simulation_plan_sha256` 非空/一致）；外部自带模拟标记但没有 `simulation_audit` 的输入只能在 inspect 阶段查看，绝不能成为分析轨数据集。需要可分析的模拟数据，用 `mrp simulate` 由已确认计划生成。

模拟生成：`mrp simulate --dir <project> --plan <已确认 simulation PL-id>`。它要求计划引用且确认了问卷/抽样计划、复验两族比例（`coverage_ratio` 与各 `key_distributions[].probabilities` 之和为 1）；生成行数 `ceil(planned_sample_size × coverage_ratio)`，低于 `minimum_runnable_n` 直接拒绝而非悄悄扩容；同一计划/种子/输入确定性复现。生成数据写入计划 `output`（受保护、不得覆盖输入），登记为 simulated 新输入并绑定 `simulation_audit` 产物，另登记 `simulation_distributions` 分布审计；模拟只用于 `pipeline_rehearsal | teaching | method_pretest`，报告头/审计会声明不得当作真实总体或市场结论。开放文本只按 `text_policy: blank|placeholder`，不生成真实姓名/电话/邮箱等 PII。问卷 item 的可选 `sensitive` 布尔元数据现在实际生效：`true` 强制该变量（矩阵项作用于全部行变量）在模拟中整列为空且不得被关键分布、构造相关 `construct_profiles` 或技术变量生成；`false` 明确声明该字段非个人数据，可用于 `adopt_food_contact`、`brand_identity`、`mobile_usage_frequency` 等名称含歧义词的合法构念；省略则沿用保守词法规则，`contact_email`、`emergency_contact`、`contact_wechat`、`wechat_id`、`passport_number` 等会被推断排除。明确个人标识（如 customer_email、mobile_number、wechat_id、bank_account）不能标为 `sensitive:false`，提交校验即拒绝。最终生成后运行时再次强制排除列全缺失，并在 `simulation_audit.privacy_exclusions` 记录实际分类、依据与最终非空计数（必为 0）；`sensitive:false` 是经确认问卷的语义声明，运行时不能替作者证明其真实含义。

选择轨道：`mrp track set --dir <project> --track <analysis|rehearsal> --dataset IN-… --decision D-…`，其中决策应是已确认且 active 的 `data` 门决策；`mrp track status --dir <project>` 只读查看两个槽位与派生的 `tracks.mode`、`release_class`。`analysis` 是唯一当前分析轨；`rehearsal` 是演练轨。`tracks.mode` 由槽位来源派生：无轨 `undecided`；真实轨 `real`；模拟轨 `simulated_rehearsal`；两槽来源不同为 `separate_tracks`（并存但不合并）。`release_class` 只由 analysis 轨来源决定：real → `evidence`，simulated → `rehearsal`；切换模式不改变发布类别，切换分析轨会使旧下游产物/评审失效。

`mrp quality --dir <project> --plan <已确认 quality PL-id> [--include-value-previews]`：先复验父数据集来源/轨道/哈希/标记/审计，再依次执行 `drop_duplicates`、`drop_missing`、`impute`（median/mean/mode/constant）、`range_to_missing`、`reverse_score`、`derive` 等显式操作；输出**新的**衍生数据集（新输入 id），原文件不覆盖；受限输出路径保护；模拟标记列必须原样保留。登记衍生输入的 provenance（父输入、链条、质量计划 id/哈希、模拟审计/计划哈希），新 `data_profile` 与 `data_processing_log` 产物；父数据下游产物失效、相关评审 stale。清洗不会把模拟变成真实，也不会自动改变分析轨。模拟审计是原始生成根输出的来源凭证，不因清洗被当作下游消费者撤销；派生输入以累积质量父链绑定该根审计。确认质量计划并 `quality` 后，用 `track set --track analysis --dataset <新衍生 IN-id>` 切到衍生输入即可正常 `analyze`；校验逐层重验文件哈希、质量计划、来源与根模拟计划哈希，不要求衍生文件哈希等于原始生成输出。

`derive` 只接受受限的算术、比较和布尔语法：显式列名（非常规列名用反引号）、受支持的字面量与白名单运算；字符串只用于 `==`／`!=` 比较。不允许函数调用、属性访问、下标或索引、链式比较及其他越界语法，违反时以结构化输入错误退出 2，不会进入求值。它是专门的受控派生语法，不是通用表达式求值器。

质量流程的新 `data_profile` 同样默认不写样本值预览；只有显式 `--include-value-previews` 才包含每列前几个非空样本值，可能泄露敏感数据，仅用于可信材料。清洗写出的新衍生 CSV 是下游登记的输入：CSV 导出对可能被电子表格当作公式执行的文本单元格前加 ASCII 单引号 `'`，数值保持原值和精度；因此重新读取衍生 CSV 时，被中和的文本单元格会带上该前缀并继续进入后续分析或报告，不是与原始文本逐字节一致的无损往返。父文件不被覆盖、仍保持原始内容；需要按原文核对时回看受管父输入，不把有意中和当作清洗错误。

执行前交叉核验（`quality/simulate/analyze/forecast/report compose/render report/finalize` 等相应环节）：输入已在 `inputs` 登记且是当前分析轨本身或其衍生链成员；磁盘 SHA-256 等于登记值（不符 `HASH_MISMATCH`，不静默重登记）；行级标记符合来源；模拟数据必须绑定可核验审计（审计产物存在且哈希一致、`simulation_plan_sha256`/`output_sha256`/问卷/抽样哈希吻合；缺失审计 `PROVENANCE_SIMULATION_UNVERIFIED`，不符 `PROVENANCE_AUDIT_MISMATCH`）；质量链保留标记；轨道与 `release_class` 一致，不合并两轨。冲突属状态冲突（退出 3、零写入）。报告只可引用当前有效且同轨的 `succeeded/partial` 结果。

## 7. 分析、预测与诚实状态

- `mrp analyze --dir <project> --plan <已确认 analysis PL-id>`：要求计划类型/哈希/绑定决策有效、`method` 门有效、输入 provenance 通过；按计划顺序逐方法执行，一个方法失败不终止其他方法；产物 `analysis_results`（kind）状态由各方法聚合为 `succeeded | partial | failed`，登记为版本化 JSON。
- 支持 15 种方法：`descriptive`、`weighted_estimate`、`t_test`、`paired_t_test`、`mann_whitney`、`wilcoxon`、`anova`、`kruskal`、`chi_square`、`correlation`、`linear_regression`、`logistic_regression`、`reliability`、`factor_analysis`、`kmeans`。只有计划列出的方法会执行；不要向用户宣称运行时实现了 SEM、conjoint、因果识别设计或自动多重性校正。
- `mrp forecast --dir <project> --plan <已确认 forecast PL-id>`：同样重验 method 门与 provenance；要求计划含 `naive` 基线、`intervals` 同时含 0.8 与 0.95，`arima` 显式 `order`，`sarima` 与 `dynamic_regression` 显式 `order` 和 `seasonal_order`（不静默补阶数）。支持 11 种：`judgmental`、`naive`、`seasonal_naive`、`drift`、`moving_average`、`ses`、`holt`、`holt_winters`、`arima`、`sarima`、`dynamic_regression`。回测与最终拟合共享同一模型规格；`selection_policy` 为 `compare_only`（默认，不给自动选择）或 `best_by_metric`（只在最终拟合成功且回测指标可用的模型里按 `primary_metric` 选最小）；`judgmental` 明示数值只作情景对照、须有 `basis`，不伪装统计模型。结果产物 `forecast_results` 包含 `comparison`、`model_details`、`forecast_rows`、`backtest_rows`、`selected_model`、失败/披露信息。
- **状态语义**：全成功成功退出 0；部分失败登记 `partial` 产物并**退出 4**（`EXECUTION_PARTIAL`），错误详情带产物 id/路径/失败方法/披露，必须进入报告与 release 审查；全部失败登记 `failed` 产物与诊断并**退出 4**（`ALL_METHODS_FAILED`），不得作为结论/报告依据；预测无任一最终拟合成功模型同样失败退出 4，最终拟合失败模型不可入选。不要把退出 4 当成「没发生」：结果已按失败/部分登记。重跑成功会 supersede 旧结果并使依赖它的报告/评审失效。

## 8. 评审：风险调整的证据链，不固定两轮

原则：**实质评审 + 风险调整轮次**。没有「必须初审+复核两轮」；小项目一次实质评审无阻塞即可 `passed`，有阻塞就必须继续，直到当前有效快照被证明通过。

1. **确定主体**：`--subject primary`（默认）取当前 `release.primary_deliverable_ids`；没有主交付物时报状态冲突。也可 `--subject AR-…[,AR-…]` 指定当前有效（`succeeded/partial`）产物，不能与 `primary` 混用。运行时按磁盘实算哈希抓拍不可变 `subject.artifacts[]` 与规范化 `snapshot_sha256`。审 A 版发 B 版不可能通过：重新渲染/替换/失效任一被审产物后，旧评审在 `review status`/`finalize` 重算中为 stale。若已有 primary 交付物，评审主体必须覆盖当前全部 primary，否则定稿报 stale。
2. **提交初审**：`mrp review submit --dir <project> --file <findings.json> [--subject …]`。findings 结构见 `review-v2.schema.json`：`coverage`（`lenses` 取自 `design/data_analysis/forecast/reporting/integrity`，`reviewer` 非空，`method` 可选）与 `issues[]`；运行时自动补/覆盖 `schema_version:"2.0"`、`sequence`、`kind:"initial"`、`subject`，缺 `completed_at` 时补时间。可省略 `subject`；若自带则必须与当前抓拍完全一致，否则 `REVIEW_SUBJECT_STALE`。每条 finding 必填 `id`（`F-###`）、`lens`、`severity`（`critical|major|minor|note`）、`finding`、`evidence`、`consequence`、`required_action`，id 不得重复。`issues: []` 合法但仅表示没有发现，不代表运行时确认了评审质量；覆盖声明与实质判断由评审方负责。
3. **结论由风险决定**：初审存在任一 `critical/major` → `changes_required`；否则 `passed`（`minor/note` 不阻塞）。运行时不强制第二轮，也不要求凑满五镜头；你仍应按与项目相关的镜头做实质评审，并如实声明评审者/方法。
4. **记录修订**：`mrp review revise --dir <project> --file <revision.json>`，结构见 `revision-v2.schema.json`：`review_id`、`items[]`（`issue_id`、`action`、`status: completed|declined|accepted_limitation`，可选 `changed_artifacts`、`evidence`、`reason`、`user_decision_id`、`limitation_id`）；缺 `schema_version`/`completed_at` 时运行时补。每个 `issue_id` 必须存在于该评审的 findings 且不重复。`completed` 必须给出非空 `evidence` 或 `changed_artifacts`；后者每项 `ref` 必须存在，`after_sha256` 等于登记哈希与磁盘实算哈希，`before_sha256` 可在该产物 `supersedes` 前驱链或任何已登记历史哈希中找到。运行时输出 `verified_changes`。`declined` 的 critical/major 仍计未解决，不能解除阻塞。同一 review 可多次追加修订，文件版本化为 `-revision.json`、`-revision-v2.json`…，按处置顺序取每项最新状态。
5. **接受限制三要素（缺一拒绝）**：`accepted_limitation` 必须同时有 ① `reason` 非空（为何接受而不修复）；② `user_decision_id` 指向存在、`active` 且有确认时间的决策；③ `limitation_id` 指向已登记且 `active` 的限制项。否则 `LIMITATION_UNDISCLOSED`。用户未明确同意接受时不得代写。`mrp review limitation-add --dir <project> --text "<具体限制>" [--decision D-…] [--issue F-…] [--disclosed-in AR-… …]` 登记 `L-###`；如给 `--decision` 必须是有效已确认决策。`--issue` 仅记录来源提示，不替代三要素。
6. **复核**：`mrp review recheck --dir <project> --file <findings.json> [--subject …]`。必须有上一轮非 superseded 评审。运行时读取上轮阻塞项及修订处置：复核中仍出现的新 `critical/major`（新 id）→ `reopened`（新循环，旧发现保留在历史）；上轮阻塞项仍被列出、无处置、`declined`、或 `accepted_limitation` 不满足三要素 → `changes_required`；否则 `passed`。允许新 id，不设「只能两轮」；新循环可继续修订与复核，次数由真实风险决定。不要为了凑轮次把偏好升级为阻塞，也不要把实质新缺陷藏进 minor。
7. **只读核查**：`mrp review status --dir <project>` 返回 `latest_review`、历史评审、修订、限制项、`stale_detected` 与重算的 `release_check`（`ok/stale_reviews/open_blockers/undisclosed_limitations/blockers`）。最新评审 `outcome != passed`、主体 stale、任何未解除阻塞、或 active 限制未在当前有效报告产物披露，都会阻塞发布；相应错误码可为 `REVIEW_BLOCKERS_OPEN`、`REVIEW_SUBJECT_STALE`、`LIMITATION_UNDISCLOSED`（一般退出 3；`finalize` 以验收失败退出 5）。

评审必须实质：独立于当轮作者的评审者/方法（运行时只记录声明不能验证独立性）、逐项证据定位、对不合理修订不要放水；`report compose` 会把进入报告的有效限制写入 `disclosed_in`，因此接受限制后要重新组合/渲染，使披露绑定当前有效报告产物。

## 9. 报告组合与 DOCX：Agent 写解释，运行时生成事实

**分工铁律**：所有数字、估计、区间、p 值、诊断、样本量/分母、权重、模型比较/回测、预测值与区间、表格、图描述符、数据与来源清单、计划/结果哈希、轨道与演练标记、执行失败披露、限制、评审与版本信息，由运行时从有效产物生成。你只写有依据的解释与叙述：背景、问题、方法解释、结果解读、建议、局限措辞。**Agent 不手写数字、不手抄结果、不编造来源、不直接生成最终 DOCX 或伪造 manifest**。

1. 起草 `report-spec.json`（`report-spec-v2.schema.json`，必填 `schema_version:"2.0"`；可选 `title`、`profile: academic|professional`、`result_artifact_ids`、`table_descriptors`、`figures`、`symbols`、`allowed_numbers`、`require_sections`、`inference_boundary`、`include_simulated_notice`）。省略 `result_artifact_ids` 时自动取当前有效（`succeeded/partial`）的分析/预测结果；只有 failed 结果时拒绝组合。显式列出时须均为当前有效、同轨；真实与模拟结果不能进同一报告。表格/图必须给出面向读者的标题、列/轴标签与单位、分母/样本量、来源、必要注释；裸英文默认标签、内部 `snake_case` 变量名、空单位会被拒或要求映射。公式符号在 `symbols` 定义；`allowed_numbers` 仅限有来源与理由的少量字面数字（如研究年份、量表上下限）。
2. 起草 `narrative.md`：可以写标题/段落/解释，不写具体结果数字。只用运行时 token：
   - 数值 `[[v:<result_id>.<path>]]`，例如 `[[v:AR-013:desc_descriptive.estimates.0.value]]`；路径指向报告模型中该结果的标量，支持 `values.*` 简写，不能指向字典/列表；由运行时按统一格式渲染。
   - 表格 `[[table:<table_id>]]`；表格 id 通常是 `<结果产物AR-id>:<原表id>`，也可用唯一后缀。表格作为运行时自动块展开。
   - 图 `[[figure:<figure_id>]]`（来自 spec 的图描述符）；`[[source:<input|plan|artifact|provenance>:<id>]]`；限制 `[[limitation:<L-id>]]`。
   - 未解析/未知 token、错误路径、跨轨或失效来源 → `REPORT_TOKEN_UNRESOLVED` 等结构化错误，带行:列；不要绕过 token 硬写数字。正文/标题/列表里的阿拉伯数字会被溯源扫描（自动生成块、代码块、数学环境按规则排除）；无法在报告模型值/允许词表中追溯即 `REPORT_NUMBER_UNTRACEABLE`。占位 `[TODO]`、`[TBD]`、尖括号占位、`待补充/待填写/XXX` 等为 `REPORT_PLACEHOLDER`；章节缺失/空、有分析却无结果表、有预测却无比较/最终预测、演练声明缺失等也会被拒。
3. `mrp report compose --dir <project> --spec <spec.json> --narrative <narrative.md>`：校验输入与轨道后生成成对的 `report_model`（JSON 产物，含 `meta/results/tables/figures/sources/limitations/allowed_numbers/snapshot_sha256`）与 `report_source`（Markdown 产物），旧报告被 supersede，下游失效；把写入报告的有效限制记入 `disclosed_in`。内容问题在 compose 阶段为输入错误（退出 2，如 `REPORT_TOKEN_UNRESOLVED/REPORT_PLACEHOLDER/REPORT_NUMBER_UNTRACEABLE`）。输出返回 `report_model`、`report_source` 的产物 id/路径/哈希、`snapshot_sha256`、`token_counts`、`disclosed_limitations`、失效列表与 release 状态变化。
4. `mrp report check --dir <project> [--report <AR-id 或 Markdown 路径>] [--model <report_model AR-id>]` 只读验收：默认检查最新有效 `report_source/report_model`；复验模型/源文件哈希、`snapshot_sha256`、绑定结果仍当前有效同轨，再跑占位、数字溯源、加权一致性、结构覆盖、失败/演练披露与来源完整性检查。内容验收失败通常退出 5；缺失/失效/哈希等前置问题按其错误码退出。
5. `mrp render --dir <project> --kind <research-design|questionnaire|sampling-fieldwork|report> --input <INPUT> [--profile academic|professional] [--toc]`：
   - `research-design --input <Markdown 路径>`：读取研究设计 Markdown（需一级标题、无 `[TODO]/[TBD]/<占位>`、图片只限本地且在工作树/源目录内、不得远程图片），Pandoc→DOCX，保留可复现的 `research_design_source` 产物；输出 `deliverables/research-design.docx`。
   - `questionnaire --input <已确认 questionnaire PL-id>`：python-docx 由已确认计划生成问卷 DOCX，先过统一问卷语义校验；输出 `deliverables/questionnaire.docx` 并登记 `questionnaire_data_dictionary` CSV。
   - `sampling-fieldwork --input <已确认 sampling PL-id>`：由已确认抽样计划生成抽样/现场方案 Markdown 再 Pandoc→DOCX；输出 `deliverables/sampling-fieldwork-plan.docx`，保留 `sampling_fieldwork_source`。
   - `report --input <有效 report_source 的 AR-id 或受管路径>`：只接受已登记且有效的 `report_source`，复验配对 `report_model`、结果绑定、数字/占位/披露/来源检查；输出 `deliverables/report.docx`；若模型/发布类别为模拟演练则输出 `deliverables/report-simulated.docx`，在首页、页眉、core properties 持续标记「模拟数据演练版」。`--profile` 省略时报告沿用模型画像、其他文档沿用项目 `audience_profile`；给定时报告必须与模型画像一致。`--toc` 仅在显式要求时为长文档生成预填充静态目录，不生成空白域。
   - 渲染校验（失败 `RENDER_VALIDATION_FAILED` 退出 4）：有效 OOXML 包、必要部件、标题结构、占位/远程图片/越界图片、Pandoc 可用性、原生 Word OMML 公式数量、图片/表格计数、LaTeX 残留、演练标记等。每次成功渲染 supersede 旧文档、登记新 DOCX 与源产物、把该种 DOCX 纳入 `release.primary_deliverable_ids`（仅当模式允许）、重建 `deliverables/manifest.json`（`artifact_manifest` 产物）；旧布局报告/相关评审失效。渲染不代替逐页验收。
6. `mrp layout-check --dir <project> --deliverable <AR-id 或受管相对路径>`：只对当前有效且哈希匹配的已登记 DOCX 交付物执行；要求 LibreOffice（`soffice`，可用 `MRP_SOFFICE` 指定）与 PyMuPDF，缺失 `DEPENDENCY_MISSING` 退出 6（草稿仍可生成查看）。运行时隔离转换 PDF、逐页分析并生成绑定目标 DOCX 的 `layout_report` 产物（`layout-report-v2.schema.json`：页数/尺寸/空白、表格单元格、检查明细、工具版本）。检查包括表头/表格边框与网格、`tblGrid` 与单元格宽度一致、矩阵首列宽度、空目录、标题孤行、原生公式渲染、读者标签与单位、表格长标识/日期/数值在 PDF 中不被拆词或缺失（`table_tokens_unbroken`）、演练标记等。运行时 `render` 自带 DOCX 兼容样式、表行防拆、表题与下表同页、自动可读列宽，不需要用 `MRP_PANDOC` 包装脚本来绕过排版缺陷；该环境变量仅用于指定真实 Pandoc 可执行文件。通过退出 0；不合格仍登记 `failed` 布局报告并返回 `LAYOUT_CHECK_FAILED` 退出 5。重渲染产生新 DOCX 哈希，旧布局报告不再满足发布门，必须对新交付物重跑。

**发布闭合**：`mrp finalize --dir <project> --decision <当前有效 release D-id>` 只有所有验收通过才在单事务把 `release.status` 置 `finalized`、写 `release_decision_id/finalized_at` 并刷新 manifest；否则通常退出 5（保留首个阻塞项的 `code`，`details` 重算清单）。定稿要求：完整性与 manifest 一致；无 stale release 依赖；每个当前 primary DOCX 有绑定其当前哈希且 `passed` 的当前布局报告；最新评审 `passed`、主体快照等于当前主交付物（覆盖全部 primary）、无未解决 critical/major、accepted_limitation 三要素齐且限制已在当前有效产物披露；若存在当前报告模型/源还重跑报告验收。`finalized` 的演练交付仍是 `release_class=rehearsal`，绝不能改写成真实证据；定稿不是免失效牌，上游变更会使 release 回退。

## 10. v2 CLI 命令面（`mrp`，切换后与 `mrp2` 同一 v2 入口）

调用方式：安装后 `mrp …`；开发/验收可用 `mrp2 …`、`python -B scripts/mrp.py …` 或 `python -B scripts/mrp_v2.py …`（后两者在源码树/解包 bundle 内；bundle 只带 `scripts/mrp.py`）。所有命令先看 `mrp --help` 与 `mrp <command> --help`。`--version` 输出版本 JSON 信封，本公开版本为 `2.1.2`。全局 `--format json|text` 默认 `json`；`text` 只在 stderr 增加可读摘要，**stdout 始终是单个 JSON 信封**，退出码不变。

**顶层命令共 20 个**（括号里是全部实际子动作与参数；`--dir` 除 `doctor/fixture` 外均必填）：

| 命令 | 真实参数与用途 |
|---|---|
| `mrp doctor` | `[--dir DIR]` 只读检查 Python≥3.11、核心包、Pandoc、LibreOffice、PyMuPDF、可选 pyreadstat、目标目录写权限、包内资源（19 项）与可用命令；返回 `draft_ready/release_ready/failures/warnings/notes`。缺发布依赖等环境失败退出 6。 |
| `mrp init` | `--dir DIR --title TITLE [--mode full-survey] [--profile academic]`。模式取 `full-survey/design/analyze/forecast/review/pipeline-test`，画像 `academic/professional`；创建 v2 `project.json` 与基础目录；拒绝非空目录、已有 v2 状态或旧 v1 项目。 |
| `mrp resume` | `--dir DIR`。统一恢复视图：项目/发布/轨道/六门与 blockers/待答未知项与回答摘要/失效产物/stale 评审/完整性异常/事务/锁/`next_actions`。 |
| `mrp validate` | `--dir DIR`（别名 `--project-dir`）或 `--skill-dir DIR`，二选一必填。`--dir` 只读全量验收：完整性与 manifest、stale 评审、release blockers；未闭合/已定稿同一标准，未完成项目通常返回非零（见退出码）。`--skill-dir` 检查技能源码树或解包 bundle：frontmatter、13 references、20 命令说明、包内 13 Schema/4 DOCX 参考模板/2 报告模板、Python 语法、入口；`status:"ok"` 才通过，资源/文档不一致退出 6。 |
| `mrp gate` | 子动作 `status --dir DIR [--gate GATE]`；`confirm --dir DIR --gate GATE --decision-file FILE`。只列门有效性或写入一条已确认决策；门名限六门。 |
| `mrp unknown` | 子动作 `list --dir DIR [--gate GATE]`；`open --dir DIR --gate GATE --question TEXT --why TEXT [--blocking\|--non-blocking]`；`answer --dir DIR --id ID --answer-summary TEXT [--satisfied-by MATERIAL] [--evidence FILE …]`（`--evidence` 可重复）；`waive --dir DIR --id ID --reason TEXT`。 |
| `mrp plan` | 子动作 `submit --dir DIR --type {questionnaire,sampling,simulation,quality,analysis,forecast} --file FILE`；`confirm --dir DIR --plan PL-id --decision D-id`；`list --dir DIR`。 |
| `mrp mode` | 子动作 `preview --dir DIR --to MODE`（只读预演）；`switch --dir DIR --to MODE --decision D-id`（绑定 active 的 purpose 决策并传播失效）。MODE 取六种模式。 |
| `mrp inspect` | `--dir DIR --input FILE --origin {real,simulated,unknown} [--sheet SHEET] [--include-value-previews]`；`--sheet` 用于 Excel 工作表名/序号。登记输入、生成 data_profile/data_dictionary、核验模拟标记；不自动选轨。画像默认不含每列原始样本值；仅显式 `--include-value-previews` 才写入前几个非空原始值并警告，可能泄露 PII，只用于可信材料。 |
| `mrp track` | 子动作 `set --dir DIR --track {analysis,rehearsal} --dataset IN-id --decision D-id`；`status --dir DIR`。 |
| `mrp quality` | `--dir DIR --plan <已确认 quality PL-id> [--include-value-previews]`；清洗到新衍生数据集并登记报告/日志、传播失效。新画像默认不含样本值预览，显式选项才写入且可能泄露敏感数据。CSV 导出中和公式开头文本；衍生 CSV 登记为下游输入，前导 `'` 随被中和文本保留，父文件仍原始。 |
| `mrp simulate` | `--dir DIR --plan <已确认 simulation PL-id>`；确定性生成模拟数据、审计与分布表，登记新输入并设置/保留轨道。 |
| `mrp analyze` | `--dir DIR --plan <已确认 analysis PL-id>`；执行计划方法并登记 `analysis_results`；部分/全失败退出 4。 |
| `mrp forecast` | `--dir DIR --plan <已确认 forecast PL-id>`；回测+最终拟合并登记 `forecast_results`；部分/全失败退出 4。 |
| `mrp review` | 子动作 `submit --dir DIR --file FILE [--subject primary\|AR-…]`；`revise --dir DIR --file FILE`；`recheck --dir DIR --file FILE [--subject …]`；`status --dir DIR`；`limitation-add --dir DIR --text TEXT [--decision D-id] [--issue F-id] [--disclosed-in AR-id …]`（可重复）。 |
| `mrp report` | 子动作 `compose --dir DIR --spec SPEC --narrative NARRATIVE`；`check --dir DIR [--report REPORT] [--model MODEL]`。 |
| `mrp render` | `--dir DIR --kind {research-design,questionnaire,sampling-fieldwork,report} --input INPUT [--profile {academic,professional}] [--toc]`。 |
| `mrp layout-check` | `--dir DIR --deliverable DELIVERABLE`（已登记有效 DOCX 的 `AR-id` 或受管相对路径）。 |
| `mrp finalize` | `--dir DIR --decision D-id`（当前有效 `release` 门决策）；验收闭合后迁移 finalized。 |
| `mrp fixture` | `--kind {survey,forecast} --dir DIR`；仅开发/验收：在不存在或为空的新目录确定性生成通过引擎命令端到端完成的 finalized 验收项目（内置主题/种子；均为演练性质，不能当真实市场证据或正式调研交付）。 |

**输出信封**：成功 `{"ok":true,"command":"…","project":"…","state_revision":…,"result":{…},"warnings":[…],"next_actions":[…]}`；失败 `{"ok":false,"error":{"code":"…","object":"…","reason":"…","fix":["…"],"next_command":"…可选","details":{…}可选}}`。错误必有稳定 `code`、具体 `object`、中文 `reason` 与可执行 `fix`；优先读 `fix/next_command/details` 修正后重试同一命令，不要解析人类文案或猜参数。

**退出码（v2 稳定契约）**

| 退出码 | 含义 | 典型情形 |
|---|---|---|
| 0 | 成功 | 命令完成且结果为 succeeded；非阻塞 warnings 可随结果返回 |
| 1 | 内部错误 | 未预期异常；不暴露 traceback，诊断日志在系统临时目录 `mrp-logs/`，报告 `details.log_path` |
| 2 | 输入/用法/校验错误 | 参数错/缺子命令、文件缺失、坏 JSON、Schema/问卷/计划语义失败、路径保护、字段审计拒绝；`report compose` 的内容/ token/占位/数字错误默认也在此类；零写入 |
| 3 | 状态/前置条件/证据冲突 | 未确认/失效计划、门未确认、开放阻塞未知项、访谈上限、provenance/轨道冲突、哈希不符、评审 stale/阻塞、限制未披露、`validate --dir` 未通过等；零写入（执行失败已登记产物的情形除外） |
| 4 | 执行结果失败/部分失败 | `analyze/forecast` 部分或全部失败（先登记结果再报错）；`render` 的 `RENDER_VALIDATION_FAILED` |
| 5 | 验收未通过 | `report check` 内容验收、`layout-check` 布局不合格（仍登记失败布局报告）、`finalize` 验收不通过 |
| 6 | 依赖/环境/资源错误 | 缺 Pandoc/LibreOffice/PyMuPDF、权限不足、资源缺失/无效、`validate --skill-dir` 自检失败；缺发布验收依赖时草稿可生成但不能 layout-check/finalize |
| 130 | 用户中断 | 命令取消，事务回滚，状态保持命令前 |

排障顺序：先读错误对象 → `mrp resume --dir <project>`（或 `mrp doctor`）→ 依 `fix/next_actions` 修复来源/计划/门/评审，不要手改状态。`validate --dir` 是闭合验收，不是过程中每一步的健康检查；中途用 `resume`。

## 11. 标准推进顺序（按需裁剪，不跳硬门）

1. `mrp doctor` → `mrp init` → `mrp resume`。
2. 研究设计阶段：purpose 决策记录；关键未知项登记/回答/跳过；design 决策记录；`questionnaire/sampling` 计划提交并确认；需要时 `render research-design/questionnaire/sampling-fieldwork` 并逐页验收。
3. 数据阶段：有真实数据则 `inspect --origin real`、`track set --track analysis`；画像默认不输出原始值预览，只有可信材料确需核对时才显式加 `--include-value-previews`（可能泄露 PII）。无真实数据且用户同意演练则提交并确认 questionnaire/sampling/simulation 计划、`simulate`（自动登记模拟审计与演练/分析轨），或继续用真实轨并另存 rehearsal 槽。需要清洗时提交确认 quality 计划并 `quality`（受限派生语法；CSV 中和及衍生前缀边界见上），把新衍生输入设为分析轨（`track set`）再分析。
4. 方法阶段：method 决策；提交确认 analysis/forecast 计划；`analyze`/`forecast`。退出 4 时先读结果里的失败原因，决定修计划重跑或在限制/披露中诚实处理。
5. 评审阶段：报告组合前或按风险安排对结果/交付物的实质评审；`review submit` → 必要时 `limitation-add`/`revise`/`recheck`（次数由风险决定）→ `review status` 无阻塞。若修订改变被审产物，需重新组合/渲染并针对新快照复核。
6. 交付阶段：`report compose` → `report check` → `render --kind report`（并确保其它必交 DOCX 已渲染）→ 对每份当前 primary DOCX `layout-check` → 有 stale 则重审/重验 → release 决策记录 → `finalize` → `validate --dir`（应退出 0）→ `validate --skill-dir .`（维护技能时）。

## 12. 模式与状态诚实边界

六种入口不锁死：`full-survey` 主交付含研究设计/问卷/抽样方案/报告四类 DOCX；`design` 为前三类；`analyze/forecast/review/pipeline-test` 为报告 DOCX。`mrp mode preview` 只读列出交付物增减、轨道/发布类别（不自动变）、将失效产物/评审、缺失目录；`mrp mode switch` 必须绑定 active 的 `purpose` 决策，更新模式历史并使不再属于交付集合的产物失效，不删历史文件、不自动改数据轨或发布类别。目录按需创建，不承诺 init 时生成全树。

**我们诚实承诺什么、不承诺什么**

- 运行时能保证：登记对象哈希可复验、失效依赖传播、未确认/失效计划不能执行、结果状态聚合、数据轨 provenance 拒绝冲突、评审绑定准确快照、数字只能来自模型值/允许词表、布局报告绑定 DOCX 哈希、失败原子性（先校验后提交）与结构化错误。
- 运行时不能保证：用户确实在对话中同意（确认记录靠 Agent 按协议在得到明确同意后写入）；研究问题/量表/抽样/模型设定是否专业正确；评审是否独立、充分、非走过场；外部引用/文献/实地事实是否真实（须你核验并提供证据）；清洗/缺失/因果解释的合理性；任意第三方 Word 的排版；审稿方/机构标准合规（不要空称遵守某标准，除非核验现行官方要求）。
- 数据画像默认隐藏样本值不等于匿名化；显式 `--include-value-previews` 可能把敏感原始值写入画像与命令输出，CSV 公式中和也可能改变衍生文本的前导字符。运行时按显式选择执行这些边界，但不保证输入已脱敏，也不保证清洗后的文本与父表原文逐字节相同；共享产物前须按敏感数据审查。
- 运行时无网络访问、不调用 LLM、不收集遥测；只写用户指定项目目录、系统临时目录中的渲染/诊断文件。数值依赖已安装依赖版本，跨环境差异按结果/布局报告记录披露。
- 不夸大：当前公开版本为 `v2.1.2`；不得把运行时记录、合成演练、目标宿主指南或文档说明表述为超出实际验证范围的保证。支持范围与已知限制见 [README.md](README.md)，运行结果与宿主验证以实际执行记录为准。

## 13. references 索引（全部为 v2 协议）

| 文档 | 用途 |
|---|---|
| [workflow.md](references/workflow.md) | 阶段路由、六门/计划/轨道/评审/交付全流程与恢复/模式切换 |
| [socratic-collaboration.md](references/socratic-collaboration.md) | 关键未知项访谈、决策记录与自主判断边界、确认话术 |
| [problem-definition.md](references/problem-definition.md) | 决策问题、研究问题、范围、停止条件与 purpose 门 |
| [research-design.md](references/research-design.md) | 设计类型、效度/误差规划、预调研与 design 门 |
| [data-collection.md](references/data-collection.md) | 采集方式、现场/二手数据与 inspect/track 登记 |
| [measurement-questionnaire.md](references/measurement-questionnaire.md) | 操作化、量表/题型、路由、反向计分与 questionnaire 计划 |
| [sampling-estimation.md](references/sampling-estimation.md) | 总体/框/方法/样本量/权重、模拟双比例与推断边界 |
| [fieldwork-quality.md](references/fieldwork-quality.md) | 准备、培训、监控、核验、纠正与数据处理交接 |
| [data-quality.md](references/data-quality.md) | 数据剖析、缺失/异常/转换、quality 计划与质量链 |
| [analysis-selection.md](references/analysis-selection.md) | 15 种分析方法、前提/诊断、多重性披露与结果状态 |
| [forecasting.md](references/forecasting.md) | 11 种预测方法、基线/区间/显式阶数、滚动回测与选模 |
| [reporting-review.md](references/reporting-review.md) | 报告组合/token/验收、DOCX/布局与风险调整评审证据链 |
| [ethics-integrity.md](references/ethics-integrity.md) | 知情/隐私、真实/模拟分轨、诚实披露、拒绝与升级 |
