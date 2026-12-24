# 演练示例：用合成数据看完整交付

这里的两套项目不是手写的演示文稿，而是由 `mrp fixture` 调用真实引擎，从计划、数据、计算、评审一路做到 DOCX 渲染、逐页布局验收与定稿的完整项目。

**两套演练都只使用显式合成数据。** 输入来源为 `simulated`，发布类别为 `rehearsal`，报告名为 `report-simulated.docx`。其中的企业、回答、销量、模型选择和数值只用于教学、方法预试与管线验收，不得引用为真实企业调查发现、真实销量证据或经营建议。

固定随机种子为 `20260710`，用于复现合成数据和数值；项目 ID、运行 ID 与时间戳每次重建会变化，不承诺整个目录逐字节相同。

## 两套项目分别看什么

| 项目 | 模式 | 内容 |
| --- | --- | --- |
| [`regional-spice-ai`](fixtures/regional-spice-ai/) | `full-survey` | 虚拟的区域香料产业中小企业 AI 工具使用调查：研究设计、问卷、抽样与现场方案、模拟响应、多种分析、四类 DOCX |
| [`spice-sales`](fixtures/spice-sales/) | `forecast` | 虚拟的香料产品月度销量：72 期合成历史、未来 6 期、外生情景、十种预测方法、滚动回测与区间 |

### `regional-spice-ai`：完整调查演练

- 六道门都有决策记录；推断门曾被新决定替代，旧记录保留为 `superseded`，可以看到历史如何留痕。
- 问卷、抽样、模拟和分析计划经过提交校验与确认绑定。模拟响应逐行带有 `_data_origin=simulated` 与计划哈希，分析轨仍属于模拟演练，没有真实数据轨。
- 描述统计、加权估计、信度、卡方关联、相关、Logistic 回归、探索性因子分析和 K-means 聚类全部执行成功。结果只反映合成机制，不能解释为真实市场关系或因果。
- `deliverables/manifest.json` 登记四份主交付物：`research-design.docx`、`questionnaire.docx`、`sampling-fieldwork-plan.docx`、`report-simulated.docx`。每份都有绑定最终 SHA-256 的通过型布局报告。
- 评审一次通过是这个演练的设定，不代表真实项目总能一轮通过。

### `spice-sales`：经典预测演练

- 72 期合成月度历史与未来 6 期外生情景由固定生成机制和噪声种子产生；审计绑定输入与情景哈希。
- 十种方法进入最终拟合与比较。`judgmental` 不做回测、没有统计区间；其余九种完成滚动回测。被选中的模型只是这次合成演练的算法结果。
- 报告同时包含回测比较与最终预测表。判断法的区间如实留空，不伪造统计区间。

## 立即重建

先按 [README](../README.md#五分钟跑通) 安装并确认 `mrp doctor --format json` 显示渲染与布局工具可用。下面两条命令各自创建**新**项目，目标目录必须不存在或为空，不要覆盖已有调研项目：

```powershell
mrp fixture --kind survey --dir runs/survey-rehearsal
mrp fixture --kind forecast --dir runs/forecast-rehearsal
```

生成器在目标同级的隐藏暂存目录中走完真实引擎命令，成功后原子发布；中途失败不会留下半成品目标，也不会覆盖已有内容。它们是验收与教学基准，不是新项目模板，不要把示例里的确认、年份或研究决定照搬给自己的调研。

生成完成后直接打开 `deliverables/report-simulated.docx`。如果就在本仓库里，也可以打开已提交的两套演练：

- [调查演练报告](fixtures/regional-spice-ai/deliverables/report-simulated.docx)
- [预测演练报告](fixtures/spice-sales/deliverables/report-simulated.docx)

源码检出中可只读复核它们的完整性与发布闭合：

```powershell
mrp validate --dir examples/fixtures/regional-spice-ai
mrp validate --dir examples/fixtures/spice-sales
```

## 演练与真实项目的区别

演练展示“工具如何工作”，不展示“真实调查应得出什么结论”。真实项目要自行取得合法授权、完成脱敏并如实登记；`--origin real` 只是来源声明，不会把不具代表性的数据变成可外推证据。旧版历史材料不进入公开分发，也不能交给 v2 读取、验证或转换。

想用自己的脱敏数据走一遍？见[真实数据走查](../docs/walkthrough.md)；Agent 的操作规则见 [SKILL.md](../SKILL.md)。
