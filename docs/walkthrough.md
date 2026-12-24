# 用真实调查数据走一遍

这份走查假设你已经回收了一批**已获授权、已脱敏的问卷数据**，想从数据检查一路做到统计分析、评审和报告。它使用最短的 `analyze` 模式，不覆盖从零设计问卷的完整链路。

示例主题是“社区服务中心是否应增设周六上午开放时段”。其中的决定、变量名和文字仅用于展示格式，请换成你的真实内容。

> 从研究主题开始？请让 Agent 按 [SKILL.md](../SKILL.md) 从 `purpose` 与 `design` 走起，或用 `--mode full-survey` / `--mode design`。想先确认安装正常？跑一次 [合成演练](../examples/README.md) 更快。

## 0. 准备项目

```powershell
mrp doctor --dir runs/my-survey
mrp init --dir runs/my-survey --title "周末开放时段回访调查" --mode analyze --profile professional
mrp resume --dir runs/my-survey
```

`mrp resume` 会告诉你当前哪道门在等什么、下一步该准备什么。六道门 `purpose → design → data → method → inference → release` 是决策记录，不是强制访谈轮数；已有材料能回答的问题，不必重复盘问用户。

下面的草稿都放在项目的 `drafts/` 下。**先起草、请用户审阅并明确确认，再运行登记命令。** 草稿不要预填确认人、确认时间或默认批准状态。

## 1. 研究目的：先决定“为谁、回答什么”

把草稿保存为 `runs/my-survey/drafts/decision-purpose.json`，按真实用途改写：

```json
{
  "topic": "研究目的与决策用途",
  "decision": "了解现有服务对象对周末开放时段的偏好，为是否增设周六上午时段提供参考。",
  "rationale": "只描述本次回访样本的回答；不推及未覆盖居民，也不作为满意度绩效结论。",
  "evidence_refs": [],
  "supersedes": null
}
```

请用户确认目的、范围和停止条件。收到明确确认后，才登记 `purpose` 门：

```powershell
mrp gate confirm --dir runs/my-survey --gate purpose --decision-file runs/my-survey/drafts/decision-purpose.json
```

## 2. 研究设计：把解释边界说清楚

将讨论后的设计写入 `runs/my-survey/drafts/decision-design.json`。这个例子只做低风险描述统计，不预设总体推断：

```json
{
  "topic": "研究设计与解释边界",
  "decision": "使用已回收的脱敏回访表，仅做描述统计，不估计总体参数，不作因果解释。",
  "rationale": "该批数据用于了解现有服务对象的回答分布；抽样框与应答机制不足以支持总体外推。",
  "evidence_refs": [],
  "supersedes": null
}
```

用户确认后登记：

```powershell
mrp gate confirm --dir runs/my-survey --gate design --decision-file runs/my-survey/drafts/decision-design.json
```

## 3. 登记真实数据并声明来源

把脱敏问卷数据放到 `runs/my-survey/inputs/survey.csv`，然后登记并查看数据画像：

```powershell
mrp inspect --dir runs/my-survey --input runs/my-survey/inputs/survey.csv --origin real
mrp resume --dir runs/my-survey
```

`--origin real` 是数据提供方的**来源声明**，不是运行时对真实性、代表性或伦理合规的认证，也绝不能用来让模拟行冒充真实数据。

画像默认只给出结构、类型、缺失、唯一值计数和数值摘要，不写每列原始样本值。只有材料可信、确有核对需要且已获授权时，才加 `--include-value-previews`；它会把每列前几个非空值写入产物和终端输出，可能泄露个人信息。

核对列、缺失、重复与使用权限后，将决定写入 `runs/my-survey/drafts/decision-data.json`：

```json
{
  "topic": "真实数据来源与使用边界",
  "decision": "将已获授权使用的脱敏回访问卷纳入分析轨，只用于描述本次回访样本。",
  "rationale": "数据来源、许可范围与字段已核对；不把来源声明或机器校验写成代表性证明。",
  "evidence_refs": [],
  "supersedes": null
}
```

用户明确确认后，登记 `data` 门并把输入设为分析轨。`IN-001`、`D-003` 等 ID 由运行时分配，请使用前一步返回的实际值：

```powershell
mrp gate confirm --dir runs/my-survey --gate data --decision-file runs/my-survey/drafts/decision-data.json
mrp track set --dir runs/my-survey --track analysis --dataset IN-001 --decision D-003
mrp resume --dir runs/my-survey
```

## 4. 分析方法计划：提交校验，不等于批准

将下面的最小描述统计计划保存为 `runs/my-survey/drafts/analysis-plan.json`：

```json
{
  "schema_version": "2.0",
  "status": "draft",
  "input": "inputs/survey.csv",
  "methods": [
    {
      "id": "visit_profile",
      "type": "descriptive",
      "variables": ["visit_frequency", "satisfaction", "weekend_interest"],
      "rationale": "汇总三项回访变量的分布；变量按真实问卷测量与用途选定。"
    }
  ],
  "inference_scope": "只描述本次回访的可用样本，不推断总体、不作因果解释。",
  "multiplicity_disclosure": "仅此一项预先指定的描述性汇总，不作显著性检验或确认性推断。",
  "confirmed_at": "PENDING-USER-CONFIRMATION"
}
```

`status: "draft"` 和 `confirmed_at: "PENDING-USER-CONFIRMATION"` 是明确的未确认占位。Schema 只要求这里是非空字符串，占位不是授权；只有实际确认后运行的 `mrp plan confirm` 才会绑定确认记录。

```powershell
mrp plan submit --dir runs/my-survey --type analysis --file runs/my-survey/drafts/analysis-plan.json
```

提交只做 Schema 与语义校验、版本化为 `proposed`，不会执行计划。请用户核对方法、变量、推断范围与限制，并写入 `runs/my-survey/drafts/decision-method.json`：

```json
{
  "topic": "分析方法与解释边界",
  "decision": "仅对 visit_frequency、satisfaction、weekend_interest 做描述统计，不进行显著性检验或因果解释。",
  "rationale": "研究目的限于了解本次回访样本的回答分布；变量与分析深度和用途相称。",
  "evidence_refs": [],
  "supersedes": null
}
```

用户分别确认方法决策和该方法计划后，再运行：

```powershell
mrp gate confirm --dir runs/my-survey --gate method --decision-file runs/my-survey/drafts/decision-method.json
mrp plan confirm --dir runs/my-survey --plan PL-001 --decision D-004
mrp analyze --dir runs/my-survey --plan PL-001
```

执行成功后，输出信封的 `result.artifact.path` 通常为 `artifacts/AR-003-analysis_results.json`。到这里，真实来源样本已经过决策门、数据登记、计划确认和实际计算。

## 5. 接下来

分析结果不是报告，更不是自动发布许可。按 [工作流参考](../references/workflow.md) 继续：

1. 与用户确认哪些结论可说、哪些不可说，登记 `inference` 决策。
2. 对报告或交付物做实质评审；有阻塞项就修订并复核，被审产物一变就要重审新快照。
3. 用 `mrp report compose` 组合结果，再用 `report check`、`render` 和 `layout-check` 生成并验收 DOCX。
4. 取得针对当前交付物的发布决定，运行 `mrp finalize`，最后用 `mrp validate --dir runs/my-survey` 闭合验收。

每一步的确认只覆盖实际展示过的内容；不要因为用户批准了研究方案，就默认放行后面的结论边界或发布。
