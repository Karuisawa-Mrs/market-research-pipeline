# 合成演练示例：全部是 rehearsal，不是真实证据

`examples/fixtures/` 下的两套项目由 v2 夹具生成器通过真实引擎命令端到端创建、评审并定稿。它们**全部使用显式合成数据**：输入登记为 `origin=simulated`，发布类别为 `rehearsal`，报告文件名为 `report-simulated.docx`。两套项目中的企业、回答、销量、模型选择和数值均只用于演练，不得当作真实企业调查发现、真实销量证据或市场结论引用，也不得用于信贷、监管、政策或经营判断。

固定随机种子 `20260710` 用于保持合成数据与数值可复现；项目／运行标识与时间戳每次重建会变化，不承诺整个项目目录逐字节相同。

## 两套演练各看什么

| 演练项目 | 模式 | 内容 | 最终状态与发布类别 |
| --- | --- | --- | --- |
| [`regional-spice-ai`](fixtures/regional-spice-ai/) | `full-survey` | 虚拟的区域香料产业中小企业 AI 工具使用调查：研究设计、问卷、抽样与现场方案、模拟响应、多种分析、四类 DOCX 与逐页布局验收 | `finalized`／`rehearsal` |
| [`spice-sales`](fixtures/spice-sales/) | `forecast` | 虚拟的香料产品月度销量序列：72 期合成历史、未来 6 期、外生情景、十种预测方法、滚动回测与区间 | `finalized`／`rehearsal` |

### `regional-spice-ai`：完整调查演练

- 六道门均有决策记录；推断门曾由新决定替代旧记录，历史保留为 `superseded`，所以可以看到同一门不止一条决策。
- 问卷、抽样、模拟和分析计划经过提交校验与确认绑定；模拟响应逐行携带 `_data_origin=simulated` 与计划哈希，分析轨为模拟演练，没有另设真实数据轨。
- 计划中的描述统计、加权估计、信度、卡方关联、相关、Logistic 回归、探索性因子分析和 K 均值聚类均执行成功。相关与回归等结果只反映合成机制，不能解释为真实市场关系或因果。
- `manifest.json` 登记四份主交付物：`research-design.docx`、`questionnaire.docx`、`sampling-fieldwork-plan.docx`、`report-simulated.docx`；每份 DOCX 都有绑定最终 SHA-256 的通过型布局报告。评审一次通过是演练设定，不代表真实项目总是一轮即可。

### `spice-sales`：经典预测演练

- 72 期合成月度历史与未来 6 期外生情景由固定生成机制和噪声种子产生；审计绑定输入与情景哈希，发布类别仍为 `rehearsal`。
- 十种方法进入最终拟合并参与比较；`judgmental` 不进行回测且没有统计模型区间，其余九种完成滚动回测。选出的模型只是本次合成演练的算法结果，不是真实销量预测建议。
- 报告包含回测比较与最终预测表。判断法的区间为空值并如实呈现，不伪造统计区间；最终报告同样标记为模拟演练。

## 立即重建

先按 [README](../README.md#安装与运行环境) 安装运行时并确认 `mrp doctor --format json` 显示所需渲染与布局工具可用。以下命令创建**新**项目；目标目录必须不存在或为空，也不要覆盖已有调研项目。

```powershell
mrp fixture --kind survey --dir runs/survey-rehearsal
mrp fixture --kind forecast --dir runs/forecast-rehearsal
```

生成器在与目标同级的隐藏暂存目录中通过引擎命令完成全链路（含评审、DOCX 渲染、逐页布局验收与定稿），成功后原子发布；中途失败不会留下半成品目标，也不会覆盖已有内容。重建两套演练可用于检查安装是否完整、查看决策／计划／评审 JSON 的实际形态，但它们不是新项目的模板：请勿把示例中的确认、年份或研究决定照搬给自己的调研。

目标目录生成后，可以直接打开 `deliverables/report-simulated.docx`。若从源码检出运行，也可以只读复核仓库内已提交的两套项目：

```powershell
mrp validate --dir examples/fixtures/regional-spice-ai
mrp validate --dir examples/fixtures/spice-sales
```

`validate --dir` 检查完整性与发布闭合，因此适合已定稿的演练或发布前验收；日常查看尚未完成的项目进度请用 `mrp resume --dir <project>`。

## 与真实项目的区别

这些演练展示的是“工具如何工作”，不是“真实调查应得出什么结论”。真实来源数据需要你自行取得合法授权、完成脱敏并如实登记，运行时的 `--origin real` 只是来源声明，不会把不具代表性的数据变成可外推证据。旧版历史材料不属于公开分发，不供 v2 读取、验证或转换，也不用于入门；当前 v2 协议见 [SKILL.md](../SKILL.md)，可复制的真实数据短走查见 [README](../README.md#用真实调查数据走一遍)。
