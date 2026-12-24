# 工作流参考：从研究起点到发布闭合

本页展开 [SKILL.md](../SKILL.md) 的操作流程，适合需要恢复现场、判断入口或排查失效时查阅。所有受管状态只经 `mrp` 写入；Agent 只在 `drafts/` 或项目外写草稿。

## 1. 先选入口，再恢复现场

| 用户带来的材料 | 建议入口 | 第一步 |
| --- | --- | --- |
| 只有主题或决策困惑 | `full-survey` 或 `design` | 先澄清用途与范围，不要直接抛长问卷 |
| 已有问卷／抽样草稿，要落地或预试 | `design`，或从 `full-survey` 接入 | 把已有内容整理成受管计划，先核查语义、路由与证据；材料能回答的不再问 |
| 已有真实 CSV／XLSX／SAV | `analyze`；还需要设计交付时用 `full-survey` | `inspect --origin real` → 确认 `data` 决策 → `track set`，再定分析方法 |
| 已有月度／季度序列要做预测 | `forecast` | 明确目标、频率、步长、决策用途与外生情景，检查时间顺序与泄漏 |
| 没有真实数据，只想验证方法或管线 | `pipeline-test` 或对应模式，加显式模拟 | 用户同意后确认问卷、抽样和模拟计划，生成带审计的模拟数据，始终保留 `rehearsal` |
| 已有结果或草稿，需要评审或修补 | `review` 或对应模式 | 先确认有效产物与快照，再按发现修订、复核 |

中途加入不是重新开始。`mrp resume --dir <project>` 会返回项目、发布、轨道、门、未知项、失效产物、完整性异常、stale 评审、限制、待处理事务、锁与 `next_actions`。先恢复，再决定问什么、写什么。

新项目用 `mrp init --dir <project> --title "<标题>" [--mode MODE] [--profile academic|professional]` 创建。目标目录必须不存在或为空；v2 不覆盖或迁移旧项目。环境不确定时先运行 `mrp doctor`。

## 2. 项目里什么由谁管

唯一状态真相是 `project.json`（`schema_version:"2.0"`）。受管布局如下：

| 路径 | 内容 | 规则 |
| --- | --- | --- |
| `inputs/IN-xxx/` | 登记后的原始与衍生输入 | 不可变，按登记哈希复验 |
| `drafts/` | 决定、计划、叙述草稿 | 可自由修改；不进入 manifest |
| `plans/PL-xxx-<type>-vN.json` | 校验后的计划版本 | 不原地改；新内容提交新版本 |
| `artifacts/` | 版本化结果、报告模型、布局报告等 | 只由运行时登记 |
| `deliverables/` | 主交付 DOCX 与 manifest | 只经事务替换，保留旧版 |
| `reviews/` | 评审发现、修订与限制 | 只经评审命令追加 |
| `logs/events.jsonl`、`.mrp/tx/` | 事务事件、暂存与恢复现场 | 不手改、不删除来绕过冲突 |

## 3. 六门：每门要交出什么决定

依赖顺序为 `purpose → design → data → method → inference → release`。查看用 `mrp gate status --dir <project> [--gate <gate>]`，登记用 `mrp gate confirm --dir <project> --gate <gate> --decision-file <json>`。

| 门 | 决定内容 | 常见证据或 blocker |
| --- | --- | --- |
| `purpose` | 用途、研究问题、受众、总体范围、停止条件 | 无上游，不能声明 `depends_on`；无开放阻塞未知项 |
| `design` | 设计类型、总体与框、问卷／量表、抽样与现场方案 | 常引用已登记的问卷／抽样计划；计划文本本身不是设计质量证明 |
| `data` | 真实或模拟、使用边界、清洗与权重规则、当前分析轨 | `track set`、质量与模拟计划都要求该门有效 |
| `method` | 方法组合、前提、基线、区间、阶数与多重性披露 | `analyze`／`forecast` 执行前重验 method 门与 provenance |
| `inference` | 支持与不支持的结论、外推边界、限制 | 引用的结果必须当前有效且同轨；边界必须写到实际结果能支撑的程度 |
| `release` | 发布画像与类别、限制处置、交付范围与是否发布 | `finalize` 要求当前有效 release 决策并重算全部验收项 |

决策草稿写 `topic/decision/rationale`，可选 `evidence_refs/depends_on/confirmed_at/channel/supersedes`。`decision` 要具体到决定，`rationale` 要说明为什么，不写“已确认”“按要求”之类空话。手动给 `confirmed_at` 只能如实记录确认发生的时点，不补签历史。

**证据引用**：依赖受管对象时写 `{"kind":"artifact|input|plan","ref":"AR-…/IN-…/PL-…","sha256":"<登记哈希>"}`。运行时复验能解析的登记引用；哈希缺失或不符会挡门。外部材料不要把哈希塞进 `evidence_refs` 期待验证，应先核验事实、写进 rationale，或先形成受管产物。无 `sha256` 的条目只是记录，不产生哈希保证。

**改决定**：追加新记录并让 `supersedes` 指向旧记录，旧记录保留为 `superseded`。批准范围仅限用户看过并明确同意的内容；执行后才形成的结论边界、具体限制和发布要重新展示、重新确认。若发现越权写入，停止新的确认，不删除或倒签历史，以新记录更正并披露真实审阅时点。

## 4. 澄清未知项与计划确认

未知项只在该问题会改变决定时登记：先 `unknown open ... --question --why`，用户回答后 `unknown answer ... --answer-summary`。已有材料能直接回答的，用 `--satisfied-by` 关闭；只有用户明确同意跳过才 `unknown waive`。同一项目同时只有一个 `pending` 项；默认每门 8 问、总计 40 问，命中后停止盘问，由用户决定收窄范围，没有自动扩限命令。对话方法见 [socratic-collaboration.md](socratic-collaboration.md)。

六类计划与 Schema：

| 类型 | 管辖门 | 提交前重点检查 |
| --- | --- | --- |
| `questionnaire` | `design` | 题型、选项、编码、计分、矩阵与路由都使用受支持字段 |
| `sampling` | `design` | 总体、框、抽样方法、计划样本量、期望回收、配额、推断与现场边界 |
| `simulation` | `data` | 引用已确认问卷和抽样计划；比例之和为 1；最低可运行量有依据；`separate_from_real:true` |
| `quality` | `data` | 输入为受管父数据；操作顺序、参数与输出路径明确 |
| `analysis` | `method` | 输入、变量、方法配置、权重、推断范围与 `multiplicity_disclosure` |
| `forecast` | `method` | 时间列、目标、频率、步长、外生列、回测、区间、选模与缺失期策略 |

提交与确认是两步：

```powershell
mrp plan submit --dir <project> --type <type> --file <draft.json>
mrp plan list --dir <project>
mrp plan confirm --dir <project> --plan PL-… --decision D-…
```

`submit` 先做 Schema 与语义／字段审计，通过后存为不可变版本并记为 `proposed`；未知字段、被拒绝字段和旧字段不会被静默忽略。只有用户明确同意后，`confirm` 才在计划仍为 `proposed`、哈希未变、管辖门有效时绑定决策并转为 `confirmed`。修改已确认内容必须提交新版本、重新确认。执行命令只认有效计划 ID。

## 5. 数据、模拟与质量链

**登记真实数据。**

```powershell
mrp inspect --dir <project> --input data.csv --origin real
mrp track set --dir <project> --track analysis --dataset IN-… --decision D-…
mrp track status --dir <project>
```

`inspect` 登记输入哈希、来源声明，输出默认隐藏样本值的画像与数据字典。`origin=unknown` 只能查看；外部 `simulated` 文件若没有运行时审计也只能查看；`real` 数据出现模拟标记列会告警并挡住轨道核验。来源声明不认证真实性或代表性。

**生成模拟演练。** 先确认问卷、抽样计划，再确认 `simulation` 计划。明确目的、样本量、覆盖比例、最低可运行量及依据、关键分布、构念与技术变量、缺失、文本策略、种子、输出和 `separate_from_real:true`，并引用受管问卷与抽样计划。

```powershell
mrp simulate --dir <project> --plan <已确认 simulation PL-…>
```

运行时检查比例、按 `ceil(样本量 × 覆盖比例)` 生成，行数不足下限直接拒绝；同一计划、种子和输入确定复现。每行带 `_data_origin="simulated"` 与计划哈希，产物包括模拟输入、`simulation_audit` 与 `simulation_distributions`。`sensitive:true` 强制相关列全空；明确标识不能标为 `sensitive:false`；最终隐私排除在审计中报告零非空计数。若 analysis 槽为空，模拟输入可自动进入；已有真实 analysis 时保留为独立轨道，绝不混算。

**清洗成新衍生输入。**

```powershell
mrp quality --dir <project> --plan <已确认 quality PL-…> [--include-value-previews]
```

支持 `drop_duplicates`、`drop_missing`、`impute`（median／mean／mode／constant）、`range_to_missing`、`reverse_score`、`derive`。运行时先复验父输入，再写新 `IN-id`、新画像与处理日志，父文件不动；模拟标记列保留，根模拟审计通过父链继续有效。清洗不改变 analysis 槽；要分析衍生结果，先 `track set --track analysis --dataset <新 IN-id>`。细节见 [data-quality.md](data-quality.md)。

**两条容易踩的边界：**

- CSV 公式防护会给可被表格解释为公式的文本前加 `'`，数值不变。衍生 CSV 是正式下游输入，因此前缀会进入后续分析和报告；不是原文的逐字节往返。
- `derive` 只接受白名单算术、比较、布尔语法和显式列名；字符串仅 `==`／`!=`。越界语法在求值前退出 2，不要用它调用函数或绕过方法边界。

## 6. 执行、失效与恢复

`mrp analyze --dir <project> --plan PL-…` 和 `mrp forecast --dir <project> --plan PL-…` 会重验计划、门、输入哈希、来源标记、审计与轨道。方法逐个执行；全成功退出 0，部分失败先登记 `partial` 再退出 4，全部失败登记 `failed` 退出 4。退出 4 的结果已经落盘，必须说明失败方法；`failed` 不能作为报告依据。

登记产物记录 `inputs`、`depends_on` 与 `provenance`。上游变化会沿依赖图把下游标为 `invalidated`，相关评审变 `stale`，已验证或定稿状态回退。触发变化包括：新输入或换轨、新计划版本与结果、重新渲染、质量清洗、模式切换。

恢复顺序：**处理阻塞未知项与门 → 从源头修复或重建失效链 → 重新执行 → 重新组合并渲染 → 重审新快照 → 重跑布局验收**。不要手改 `invalidated/superseded/stale`。未完成事务由 `mrp resume` 按其规则恢复，详见故障时的 `fix`、`details` 与 `next_actions`。

模式只控制交付集合：`full-survey` 四类主 DOCX；`design` 前三类；`analyze/forecast/review/pipeline-test` 以报告为主。`mrp mode preview --to <mode>` 只读预演；`mrp mode switch --to <mode> --decision <active purpose D-id>` 记录历史并传播失效，不删旧文件，也不改轨道或发布类别。

## 7. 评审、报告与定稿

- **评审**：`review submit` 抓拍当前有效产物；`critical/major` → `changes_required`，否则 `passed`。`review revise` 记录修订；`review recheck` 对处置复核，新阻塞会 `reopened`。接受限制要同时有理由、用户确认的 active 决策、active 限制，并进入当前报告披露。见 [reporting-review.md](reporting-review.md)。
- **报告**：`report compose` 只从当前有效同轨结果生成 `report_model` 与 `report_source`；叙述用受限 token，不手写数值。`report check` 只读验收；只有 `failed` 结果时拒绝组合，`partial` 必须如实呈现失败与限制。
- **DOCX**：`render --kind research-design|questionnaire|sampling-fieldwork|report` 生成对应文档。模拟来源的报告固定输出 `deliverables/report-simulated.docx` 并保留演练标记。每份当前主交付物都要 `layout-check` 绑定当前哈希；重新渲染后旧报告失效。
- **定稿**：先展示最终主交付物、结论、仍有效的限制和残余未决项，取得针对本次发布的明确同意，再登记 release 决策并 `mrp finalize --dir <project> --decision <release D-id>`。它重算完整性、报告、评审与布局验收，全通过才在同一事务定稿并刷新 manifest；否则通常退出 5、零变更。最后用 `mrp validate --dir <project>` 确认闭合，应退出 0。`finalized` 的演练仍是 `rehearsal`。

## 8. 按当前任务继续读

问题界定与范围：[problem-definition.md](problem-definition.md) · 设计与效度：[research-design.md](research-design.md) · 采集：[data-collection.md](data-collection.md) · 问卷：[measurement-questionnaire.md](measurement-questionnaire.md) · 抽样：[sampling-estimation.md](sampling-estimation.md) · 现场：[fieldwork-quality.md](fieldwork-quality.md) · 质量：[data-quality.md](data-quality.md) · 分析：[analysis-selection.md](analysis-selection.md) · 预测：[forecasting.md](forecasting.md) · 报告评审：[reporting-review.md](reporting-review.md) · 伦理：[ethics-integrity.md](ethics-integrity.md) · 协作：[socratic-collaboration.md](socratic-collaboration.md)。
