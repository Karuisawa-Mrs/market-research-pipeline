# market-research-pipeline

**简体中文** | [English overview](README.en.md)

Market Research Pipeline 是面向 AI Agent 的市场／社会调查协作协议与本地运行时 `mrp`。它把研究目的、问卷与抽样设计、真实或显式模拟的数据、统计分析、经典预测、评审和 DOCX 交付组织成可核验的证据链，而不只是生成一段读起来合理的报告。

当前公开版本：**v2.1.1**。许可证为 [Apache License 2.0](LICENSE)，相关声明见 [NOTICE](NOTICE)。

## 适合谁，不适合谁

适合：需要在 AI 协助下完成问卷设计、调查数据分析、市场预测或可复现研究报告的研究者、咨询顾问、分析师与教学团队。你仍然负责研究判断和对外发布；`mrp` 负责校验、计算、登记、追溯与验收。

不适合：把工具当作自动完成真实调查的“研究机器”、通用机器学习平台、任意 DOCX 排版器，或用于把模拟结果包装成真实市场结论。

协作分工很明确：

- **人与 Agent**：澄清决策用途，讨论研究设计，起草计划和解释，取得用户对关键决定的明确同意。
- **本地运行时 `mrp`**：校验文档与依赖，执行已确认的计划，计算结果，登记输入与产物，传播失效，组合有来源的报告并检查 DOCX。
- **边界**：运行时无网络访问、不调用 LLM、不收集遥测；它不会替用户做研究判断，也不会验证对话中是否真的发生过同意。

## 先读边界

这些不是脚注，而是使用前提：

- **模拟不是证据。** 模拟数据由已确认的计划生成并逐行标记，发布类别始终是 `rehearsal`，报告名为 `report-simulated.docx`。即使项目状态是 `finalized`，也不能把其中的数字、关系或预测当作真实企业、消费者或市场证据。
- **机器可核验不等于研究正确。** 运行时能检查记录存在、哈希一致、计划已确认、依赖有效、结果状态属实、报告数字来自生成的模型以及布局验收通过；它不能证明问卷有效、抽样可辩护、模型前提成立、因果解释成立或评审独立充分。
- **确认是协作协议，不是密码学同意书。** 只有用户明确同意后，Agent 才能登记确认、跳过未知项、接受限制或请求定稿。运行时记录 `confirmed_by`／`confirmed_at`，但无法验证用户确实同意；记录存在不能反过来充当征求同意的理由。
- **方法集有明确边界。** 当前只执行六类已登记计划中的方法：描述与加权估计、组间比较与非参检验、交叉表、相关、线性与 Logistic 回归、信度、因子分析、聚类，以及判断法、naive、季节 naive、drift、移动平均、SES、Holt、Holt-Winters、ARIMA、SARIMA、动态回归等经典预测。不提供 SEM、conjoint、因果识别、自动多重性校正或通用机器学习平台；`multiplicity_disclosure` 只是披露。判断预测必须显式给值和依据，不能伪装成统计区间。
- **渲染与验收依赖真实环境。** 需要 Python ≥ 3.11。研究设计、问卷、抽样／现场方案和报告 DOCX 的渲染与逐页验收还依赖 Pandoc、LibreOffice、PyMuPDF 及合适的中文字体；缺少发布验收依赖时可以完成部分草稿工作，但不能通过 `layout-check` 或 `finalize`。实际环境以 `mrp doctor` 为准。
- **DOCX 渲染有安全收口。** 进入 Pandoc 前会检查并改写 Markdown：只接受允许的光栅图像并内嵌为自包含数据，拒绝或移除主动原始内容，把超链接限制到安全的网页／邮件方案；输入与图像规模、外部进程输出和运行时间均有上限。Pandoc 默认在 `--sandbox` 下转换；少数发行版在沙箱内读不到外部 `reference.docx` 或 DOCX 所需数据文件时，仅针对这个明确的 `Could not find data file` 诊断，对已经清洗的 JSON AST 回退为无沙箱转换，原始 Markdown 永不直接进入回退路径。调用 LibreOffice 前还会校验 DOCX 包并隔离配置、工作目录与环境，但这些是应用层限制而非操作系统沙箱。它因此不是任意 Markdown／DOCX 的通用转换器；不符合策略的内容会明确失败或不进入成品，而不是静默执行。
- **数据画像默认少暴露，CSV 中会有意的文本前缀。** `mrp inspect` 与 `mrp quality` 生成的画像默认不写每列样本值，只保留结构、类型、缺失、唯一值与数值摘要；只有显式添加 `--include-value-previews` 才写入每列前几个非空值，可能泄露 PII，仅用于可信材料且产物应按敏感数据保管。相关 CSV 导出会给可能被电子表格当作公式执行的文本单元格前加 ASCII 单引号 `'`，数值保持原值和精度。清洗得到的新衍生 CSV 本身就是登记的下游输入，所以被中和的文本会带着该前缀进入后续分析或报告；父文件仍保持原始内容，这不是原始文本的逐字节无损往返。
- **派生不是任意代码执行。** `derive` 只接受受限的算术、比较和布尔语法：显式列名、受支持的字面量与白名单运算，字符串只用于 `==`／`!=` 比较；不允许函数调用、属性访问、下标或索引、链式比较及其他越界语法，违规会在求值前以退出码 2 拒绝。它不是通用表达式求值接口，也不要借派生绕过既定方法边界。

## 安装与运行环境

公开构建产物发布在 [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest)：wheel `market_research_pipeline-2.1.1-py3-none-any.whl`、源码包 `market_research_pipeline-2.1.1.tar.gz`、技能 bundle `market-research-pipeline-2.1.1.zip`，以及校验和与 SBOM。下载后请先核对校验和，不要把不明来源的同名包当作本发布物。

完整的依赖矩阵、校验方式和宿主准备步骤见 [安装与依赖说明](docs/hosts/install-and-dependencies.md)。

### 推荐：在隔离环境中安装 Release wheel

适合命令行使用、脚本自动化和作为本地运行时。`[layout]` 额外安装 PyMuPDF，用于逐页布局验收；不需要发布验收时可省略。**许可提示：** PyMuPDF 采用 GNU AGPL-3.0 或 Artifex 商业许可，与本项目的 Apache-2.0 不同；本项目不打包或再分发 PyMuPDF，是否安装及按何种许可使用由你自行决定，详见 [NOTICE](NOTICE)。如不能接受该可选依赖的许可，请勿安装 `[layout]`，或仅使用不依赖它的草稿与计算功能。

```powershell
# 在希望放置虚拟环境的目录执行；下面的路径换成实际下载位置
python -m venv .venv-mrp
.\.venv-mrp\Scripts\Activate.ps1        # Linux/macOS: source .venv-mrp/bin/activate
python -m pip install "<下载目录>/market_research_pipeline-2.1.1-py3-none-any.whl[layout]"
mrp --version
mrp doctor --format json
```

或者用 `pipx` 给 CLI 单独的隔离环境：

```powershell
pipx install "<下载目录>/market_research_pipeline-2.1.1-py3-none-any.whl"
pipx inject market-research-pipeline "PyMuPDF>=1.24"
mrp --version
```

裸 Python 环境、共享项目虚拟环境里直接安装可能造成依赖冲突，因此推荐上述隔离方式。

### PyPI（官方分发渠道）

PyPI 分发名为 `market-research-pipeline`；具体可用版本以 [PyPI 项目页](https://pypi.org/project/market-research-pipeline/) 为准。已发布后：

```powershell
pipx install "market-research-pipeline[layout]"
# 或在已激活的隔离 venv 中：python -m pip install "market-research-pipeline[layout]"
```

### 宿主技能 bundle

从同一 Release 下载 `market-research-pipeline-2.1.1.zip`，核对校验和后解压。压缩包根目录为 `market-research-pipeline/`，包含 `SKILL.md`、`README.md`、`README.en.md`、`CHANGELOG.md`、`LICENSE`、`NOTICE`、`references/`、`scripts/mrp.py`、`src/mrp/` 与 `bundle-manifest.json`。bundle 让宿主 Agent 读取协议并调用随包入口，但**不自带** Python 第三方依赖、Pandoc、LibreOffice 或字体，也不等于把 CLI 安装进系统 PATH。

当前公开文档只面向 **Codex** 与 **OpenCode** 两个目标宿主；v2.1.1 尚未完成宿主端重新验证，DSH、Claude Code 及其他宿主均未验证。安装目录、依赖环境和调用示例见 [Codex 指南](docs/hosts/codex.md) 与 [OpenCode 指南](docs/hosts/opencode.md)。

### 从源码构建（贡献者）

```powershell
python -m pip install -e ".[dev,layout]"
python -B scripts/build_skill_bundle.py --output dist/market-research-pipeline --archive dist/market-research-pipeline-2.1.1.zip
```

开发环境、测试分层、提交与 DCO 要求见 [CONTRIBUTING.md](CONTRIBUTING.md)。普通用户无需从源码构建。

## 快速体验：先跑一个合成演练

下面的演练不采集你的数据，也不要求先写计划。它通过真实引擎命令生成一个已定稿的**合成演练项目**，用于确认安装、渲染与布局工具可用：

```powershell
mrp doctor --format json
mrp fixture --kind survey --dir runs/demo-survey
mrp validate --dir runs/demo-survey
```

目标目录必须是新的或空的，且不要在已有项目上重跑。完整演练需要 `doctor` 所检查的核心依赖与发布验收工具。成功后打开 `runs/demo-survey/deliverables/report-simulated.docx`，并查看同目录下的研究设计、问卷和抽样／现场方案 DOCX。想看时间序列演练可运行：

```powershell
mrp fixture --kind forecast --dir runs/demo-forecast
```

两套演练分别演示完整调查链路与月度销量预测链路，输入都是显式合成数据，结果只用于教学、方法预试和管线验收。更多说明见 [演练示例](examples/README.md)。

## 用真实调查数据走一遍

下面走查适用于**已经回收了脱敏调查数据、想完成分析与后续报告**的真实来源数据项目，使用最短的 `analyze` 模式。若从研究主题和问卷开始，请用 `--mode full-survey` 或 `--mode design`，先让 Agent 按 [SKILL.md](SKILL.md) 带你完成设计、问卷与抽样计划。

示例中的研究目的、变量名和决策文字只用于展示格式，**不是替你的项目做决定**。请逐项改成真实内容并交给用户审阅。下面假定在全新项目中运行，实际 ID 以 CLI 返回为准。

### 1. 初始化

```powershell
mrp doctor --dir runs/my-survey
mrp init --dir runs/my-survey --title "我的真实调查" --mode analyze --profile professional
mrp resume --dir runs/my-survey
```

`resume` 会告诉你哪道门当前阻塞以及下一步该准备什么。六道门 `purpose → design → data → method → inference → release` 是决策记录，不是强制的访谈轮数。

### 2. 研究目的：先起草，用户明确确认后才登记

把下面的草稿保存到 `runs/my-survey/drafts/decision-purpose.json`，按真实用途改写。决策文件只写“决定什么、为什么、依据什么”；**不要预填确认人、确认时间或默认批准状态**。

```json
{
  "topic": "研究目的与决策用途",
  "decision": "了解现有服务对象对周末开放时段的偏好，为是否增设周六上午时段提供参考。",
  "rationale": "只描述本次回访样本的回答；不推及未覆盖居民，也不作为满意度绩效结论。",
  "evidence_refs": [],
  "supersedes": null
}
```

先让用户审阅并明确确认目的、范围和停止条件。**只有收到确认后**才运行：

```powershell
mrp gate confirm --dir runs/my-survey --gate purpose --decision-file runs/my-survey/drafts/decision-purpose.json
```

### 3. 研究设计：同样先讨论，再确认

将讨论后的设计写入 `runs/my-survey/drafts/decision-design.json`。示例只做低风险描述统计，因此不预设因果或总体推断：

```json
{
  "topic": "研究设计与解释边界",
  "decision": "使用已回收的脱敏回访表，仅做描述统计，不估计总体参数，不作因果解释。",
  "rationale": "该批数据用于了解现有服务对象的回答分布；抽样框与应答机制不足以支持总体外推。",
  "evidence_refs": [],
  "supersedes": null
}
```

```powershell
mrp gate confirm --dir runs/my-survey --gate design --decision-file runs/my-survey/drafts/decision-design.json
```

### 4. 登记真实数据并声明来源

把你依法取得并已脱敏的问卷数据放到 `runs/my-survey/inputs/survey.csv`。`--origin real` 是数据提供方的**来源声明**，不是运行时对真实性、代表性或伦理合规的认证；不要用模拟生成的行冒充它。

```powershell
mrp inspect --dir runs/my-survey --input runs/my-survey/inputs/survey.csv --origin real
```

默认数据剖析只给出结构、类型、缺失、唯一值计数与数值摘要，不写每列原始样本值，通常足以核对字段质量。只有材料可信、确有原文核对需要且已获授权时，才显式追加 `--include-value-previews`（例如 `mrp inspect --dir runs/my-survey --input runs/my-survey/inputs/survey.csv --origin real --include-value-previews`；清洗阶段对应 `mrp quality … --include-value-previews`）。它会把每列前几个非空样本值写入画像和命令输出，可能泄露 PII，相关产物须按敏感数据保管，不要粘贴到公开报告或 issue；默认关闭不等于数据已经匿名化。

先查看 `mrp resume --dir runs/my-survey` 及生成的剖析信息，确认列、缺失、重复与权限符合预期，再与用户确认数据用途和使用边界。将决定写入 `runs/my-survey/drafts/decision-data.json`：

```json
{
  "topic": "真实数据来源与使用边界",
  "decision": "将已获授权使用的脱敏回访问卷纳入分析轨，只用于描述本次回访样本。",
  "rationale": "数据来源、许可范围与字段已核对；不把来源声明或机器校验写成代表性证明。",
  "evidence_refs": [],
  "supersedes": null
}
```

用户明确确认后，登记 data 门并把输入设为分析轨，再查看 `mrp resume`：

```powershell
mrp gate confirm --dir runs/my-survey --gate data --decision-file runs/my-survey/drafts/decision-data.json
mrp track set --dir runs/my-survey --track analysis --dataset IN-001 --decision D-003
mrp resume --dir runs/my-survey
```

### 5. 分析方法计划：提交不等于确认

计划文件必须满足对应 JSON Schema。下面是一份最小描述统计草稿，保存为 `runs/my-survey/drafts/analysis-plan.json`。`status: "draft"` 与 `confirmed_at: "PENDING-USER-CONFIRMATION"` 是明确的**未确认占位**：Schema 要求提交时该字段是非空字符串，但它不是授权，也不会让计划变为已确认；只有用户明确同意后运行的 `mrp plan confirm` 才会绑定确认记录。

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

```powershell
mrp plan submit --dir runs/my-survey --type analysis --file runs/my-survey/drafts/analysis-plan.json
```

提交只完成校验、版本化和登记为 `proposed`。先请用户核对方法、变量、推断范围与限制，并写入 `drafts/decision-method.json`；用户分别确认方法决策和该计划后，才运行 `gate confirm` 与 `plan confirm`：

```json
{
  "topic": "分析方法与解释边界",
  "decision": "仅对 visit_frequency、satisfaction、weekend_interest 做描述统计，不进行显著性检验或因果解释。",
  "rationale": "研究目的限于了解本次回访样本的回答分布；变量与分析深度和用途相称。",
  "evidence_refs": [],
  "supersedes": null
}
```

```powershell
mrp gate confirm --dir runs/my-survey --gate method --decision-file runs/my-survey/drafts/decision-method.json
mrp plan confirm --dir runs/my-survey --plan PL-001 --decision D-004
mrp analyze --dir runs/my-survey --plan PL-001
```

执行成功后，查看输出信封中的 `result.artifact.path`（新项目通常为 `artifacts/AR-003-analysis_results.json`）与 `mrp resume` 的提示。到这里，真实来源样本已经经过门决策、数据登记、计划确认和实际计算。后续评审、报告组合、DOCX 渲染、逐页布局验收与定稿同样要逐项取得用户确认，不能因为前一步确认过就默认放行；完整命令、报告 token、评审与恢复规则见 [SKILL.md](SKILL.md) 和 [工作流参考](references/workflow.md)。

## 它如何组织一项调查

- **六道决策门**：`purpose`（为什么做、为谁做）、`design`（研究设计与测量）、`data`（真实／模拟来源与使用边界）、`method`（方法与推断范围）、`inference`（结论能说到什么程度）、`release`（是否允许交付）。改变决定会保留旧记录并以新决定替代，而不是覆盖历史。
- **先版本化计划，再执行**：问卷、抽样、模拟、质量、分析、预测六类计划经过 Schema 与语义校验，绑定有管辖权的已确认决策后才能执行；换文件、改计划或换轨道会使下游失效。
- **数据轨可追溯**：真实数据与模拟数据分轨；模拟输入必须带逐行标记、计划哈希与审计，清洗或派生输出保留谱系，不能用模拟轨的结果冒充真实证据。
- **评审绑定证据快照**：评审针对当前有效产物并绑定哈希；实质问题修复后要复核，新阻塞会重新打开问题，没有固定的评审轮数。
- **数字由运行时进入报告**：Agent 写解释和受限的 `[[v:…]]`、`[[table:…]]`、`[[figure:…]]`、`[[source:…]]`、`[[limitation:…]]` token，运行时从有效结果组合数字、来源、披露与图描述符。v2 输出图描述符文本块，不生成内嵌栅格图片。
- **交付物可验收**：研究设计、问卷、抽样／现场方案和报告为 DOCX；`layout-check` 逐页检查并生成绑定 DOCX 哈希的报告，`finalize` 在零阻断时闭合 manifest 与发布门。

## 功能范围

- 调查设计：研究目的与决策问题、问卷与测量、抽样与 fieldwork 方案、知情／隐私与诚实披露。
- 数据准备：登记 CSV／XLSX（可选 SAV），查看默认不含样本值的剖析与公式安全字典导出，按已确认质量计划清洗、执行受限 `derive` 并保留来源链；显式原始值预览与 CSV 中和前缀的边界见上。
- 统计与预测：15 种分析方法与 11 种经典预测方法；结果状态区分成功、部分失败与失败，并写入退出码与报告披露。
- 可复现交付：SHA-256 绑定、事务与锁、结构化错误信封、稳定退出码、确定性 bundle、DOCX 渲染与布局报告。

## 文档地图

| 想了解 | 入口 |
| --- | --- |
| 安装、依赖、Release 资产与宿主环境 | [安装与依赖说明](docs/hosts/install-and-dependencies.md) |
| 在 Codex 中加载技能 | [Codex 指南](docs/hosts/codex.md) |
| 在 OpenCode 中加载技能 | [OpenCode 指南](docs/hosts/opencode.md) |
| Agent 操作协议、CLI 命令面与退出码 | [SKILL.md](SKILL.md) |
| 方法规则：问题定义、设计、采集、问卷、抽样、现场、数据质量、分析、预测、报告评审、伦理 | [references/](references/) |
| 可直接查看的合成演练项目与重建方式 | [examples/README.md](examples/README.md) |
| 版本变化 | [CHANGELOG.md](CHANGELOG.md) |
| 贡献代码、文档或问题报告 | [CONTRIBUTING.md](CONTRIBUTING.md)、[SUPPORT.md](SUPPORT.md)、[Issue 模板](.github/ISSUE_TEMPLATE/) |
| 项目治理、发布与兼容原则 | [GOVERNANCE.md](GOVERNANCE.md) |
| 漏洞私报与威胁模型 | [SECURITY.md](SECURITY.md) |
| 行为准则 | [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |
| 如何引用 | [CITATION.cff](CITATION.cff) |

开发过程中的设计草稿、来源账本、重构报告与交付留档不是面向使用者的当前协议，也不构成额外功能或兼容性承诺。字段、行为和支持范围以本 README、[SKILL.md](SKILL.md)、`references/`、当前 Schema 与发行说明为准。

## 许可证与参与

- 代码与文档按 [Apache License 2.0](LICENSE) 授权；再分发时遵守 [NOTICE](NOTICE) 中的声明。
- 欢迎贡献，但提交前请阅读 [CONTRIBUTING.md](CONTRIBUTING.md)，其中包含测试、兼容性、数据隐私与 Developer Certificate of Origin 要求。
- 项目采用维护者主导的共识治理，详见 [GOVERNANCE.md](GOVERNANCE.md)。
- 安全问题请按 [SECURITY.md](SECURITY.md) **私下报告**，不要在公开 issue 中粘贴真实调查数据、个人信息、密钥或未修复漏洞细节。
- 使用问题与可公开的错误报告见 [SUPPORT.md](SUPPORT.md)；参与社区即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
