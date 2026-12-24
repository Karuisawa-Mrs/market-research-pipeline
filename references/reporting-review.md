# 报告、评审与发布：让事实来自运行时，让判断留下证据

报告不是把模型输出复制进 Word。v2 把事实（数值、表格、来源、限制）与解释（背景、方法、讨论、建议）分开：运行时组合事实，Agent 写可追溯的叙述。评审针对当前交付物快照，定稿要求所有证据同时有效。

## 1. 起草报告规格与叙述

先确认当前有效同轨的分析或预测结果，再写 `report-spec.json`（`report-spec-v2.schema.json`）：标题、`profile`、章节要求、结果范围、面向读者的表题、列名、单位、注释、图描述符、符号与少量有依据的 `allowed_numbers`。变量名用可读标签映射，不留裸 `snake_case` 或默认英文列名。

`narrative.md` 可写解释，不写具体结果数字；用 token 让运行时填入：

- `[[v:AR-…:路径]]`：结果模型中的标量；
- `[[table:<table_id>]]`、`[[figure:<figure_id>]]`：表格与图描述符块；
- `[[source:<input|plan|artifact|provenance>:<id>]]`、`[[limitation:<L-id>]]`：来源与有效限制。

规格里的表要在叙述中实际展开。正文里游离的阿拉伯数字必须能追溯到模型值或允许词表，否则报 `REPORT_NUMBER_UNTRACEABLE`。未解析 token、空章节、占位文本、有分析却无结果表、有预测却无比较或最终预测表、缺模拟声明，都会被拒。判断法没有统计区间时，报告里的空白是诚实缺失，不能补数。

```powershell
mrp report compose --dir <project> --spec <spec.json> --narrative <narrative.md>
mrp report check --dir <project> [--report <AR-id|Markdown>] [--model <AR-id>]
```

`compose` 生成成对的 `report_model` 与 `report_source`，让旧报告失效，并把实际披露的限制登记到 `disclosed_in`。`check` 只读复验哈希、快照、结果同轨有效性、占位、数字、加权一致性、结构、失败披露与来源。内容问题退出 2；验收失败通常退出 5。只有 `failed` 结果时不能组合；有 `partial` 时必须保留失败方法与限制披露。

## 2. 四类 DOCX 与逐页验收

`render` 接受四种输入：研究设计 Markdown、已确认问卷计划 ID、已确认抽样计划 ID、有效 `report_source`。它先检查结构、占位、公式、图片范围、问卷语义与报告绑定；失败不把半成品留作当前交付物。

```powershell
mrp render --dir <project> --kind research-design|questionnaire|sampling-fieldwork|report --input <INPUT> [--profile academic|professional] [--toc]
mrp layout-check --dir <project> --deliverable <AR-id 或受管相对路径>
```

模拟来源的报告固定输出 `deliverables/report-simulated.docx`，在首页、页眉与文档属性保留演练标记；不得改名、去标记或当成真实报告。每次成功渲染都会换新哈希，旧布局报告与相关评审失效。每份当前 primary DOCX 都要单独 `layout-check` 通过，才有发布资格。渲染只保证文件可读，不证明内容质量。

## 3. 实质评审，风险调整轮次

没有固定两轮。干净的当前快照可以一次实质评审 `passed`；出现 `critical/major` 就必须修订、复核，直到当前版本被证明没有阻塞。

1. **抓拍主体。** `mrp review submit --dir <project> --file findings.json [--subject primary|AR-…]`。默认 primary 覆盖当前全部主交付物；运行时按磁盘实算哈希。提交后任一被审文档变化，旧评审即 `stale`，不能继续支撑定稿。
2. **独立、有证据。** 评审者应未参与当轮起草。检查设计是否回答目标，样本、轨道、权重与缺失是否合理，解释是否过度，表格是否读者化，失败与限制是否披露。运行时只记录声明的 reviewer 与 method，不能验证独立性或评审质量。不要为了通过写空问题，也不要为凑轮次把偏好升为 major。
3. **发现决定结论。** 每条 finding 包含 id、镜头、严重度、证据、后果与要求行动。任一 `critical/major` → `changes_required`；只有 `minor/note` 或无发现 → `passed`。`issues: []` 合法，但不是运行时的质量背书。
4. **修订可核对。** `mrp review revise` 逐项记录 `completed`、`declined` 或 `accepted_limitation`。`completed` 要有真实修订证据与匹配产物哈希；同一内容确定性重渲染得到相同哈希，不算已修订，真正修改应改变源并重新组合、渲染。`declined` 的阻塞仍计未解决。新阻塞出现会 `reopened`，旧发现保留；之后 `mrp review recheck` 复核新快照，次数不设上限。

**接受限制三要素。** `accepted_limitation` 必须同时有非空 `reason`、用户确认的 active `user_decision_id`、已登记且 active 的 `limitation_id`，并由当前有效报告实际披露。先让用户看清哪条限制、为什么不修、接受的后果，取得明确同意后再登记。批准事前方案不等于接受执行后发现的限制；Agent 不得代用户接受。限制用 `mrp review limitation-add --text "<具体限制>" [--decision D-…] [--issue F-…] [--disclosed-in AR-…]` 登记，之后重新组合、渲染使披露绑定当前报告。

## 4. 发布决定与定稿

`mrp review status` 与 `mrp resume` 会重算 stale、开放阻塞与未披露限制。请用户决定发布前，先展示：当前通过评审的主交付物、最终结论、仍有效的限制与未决 minor。事前说“做完给我”不是预先发布授权。

用户明确同意发布并登记当前 `release` 决策后，才运行：

```powershell
mrp finalize --dir <project> --decision <当前有效 release D-id>
mrp validate --dir <project>
```

`finalize` 是独立全量验收，不只改状态。它检查 release 决策有效且匹配、项目未定稿；登记完整性与文件哈希一致、无失效依赖；每份当前主交付物有绑定当前 DOCX 哈希的通过布局报告，报告模型与源仍有效；最新评审 `passed`，快照覆盖全部当前主交付物，无开放阻塞或未披露限制。全部通过才在同一事务设置 `finalized`、记录发布决定与时间并刷新 manifest；任一阻断通常退出 5，零写入。

定稿不是免失效牌。上游改动仍会使依赖失效并让发布回退。演练项目即使定稿仍是 `rehearsal`。报告与评审要始终能回答：这个结论由哪份数据、计划、结果版本和限制支持，谁审了哪一版，为什么被替换的版本不再有效。
