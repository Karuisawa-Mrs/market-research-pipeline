<div align="center">

# market-research-pipeline

**让 AI 做调查，不只交一篇作文。**

从研究设计到可复现的 DOCX，一套给 AI Agent 的市场调查工作流。

[![CI](https://github.com/Karuisawa-Mrs/market-research-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Karuisawa-Mrs/market-research-pipeline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/market-research-pipeline.svg)](https://pypi.org/project/market-research-pipeline/)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[看实际产出](#先看产出) · [五分钟跑通](#五分钟跑通) · [真实数据走查](docs/walkthrough.md) · [English overview](README.en.md)

</div>

AI 很会写市场报告，也很会写出看起来很像真的数字。Market Research Pipeline（`mrp`）把市场／社会调查变成 Agent 必须按步骤完成、程序可以逐项检查的工作流。

它是两件东西：一份写给 AI Agent 的协作协议 [SKILL.md](SKILL.md)，以及一个本地确定性运行时 `mrp`。**Agent 负责理解问题、和你确认取舍、起草计划与解释；`mrp` 负责校验、计算、登记来源和验收交付物。**

你仍然主导研究。运行时不会替你判断问卷好不好、样本够不够、结论能不能外推。

## 为什么不直接让 AI 写报告？

| 只靠一份提示词 | 使用 Market Research Pipeline |
| --- | --- |
| 数字由模型“顺手”写在正文里，难以回查 | 报告里的数值、表格、来源与限制由运行时从有效结果生成；Agent 只写解释 |
| 没有数据时，模型容易补出一套合理答案 | 真实数据与模拟数据分轨；模拟报告永久标记为演练，定稿也不会变成证据 |
| 计划改了就重跑，旧结论和新结论混在一起 | 计划先校验、再确认、后执行；输入或计划一改，依赖它的结果与评审自动失效 |
| 评审像走过场，改完没改完说不清 | 评审绑定当前产物快照；阻塞项要有证据地修订、接受或重新开放 |
| 导出 Word 就算交付 | 运行时渲染 DOCX、逐页检查布局、闭合交付清单，全部通过才允许定稿 |

## 你可以用它做什么

- **从零设计一次调查**：从决策用途倒推研究问题、问卷测量、抽样与现场方案，最后得到研究设计、问卷和抽样／现场方案 DOCX。
- **分析已经回收的问卷**：登记 CSV／XLSX／SAV，检查数据质量、确认清洗规则，完成描述统计、信效度、回归、分组比较等分析，并交付有来源的报告。
- **做经典市场预测**：用滚动回测比较基线和平滑、ARIMA、SARIMA、动态回归等方法，输出带区间的预测报告。
- **没有真实数据时先演练**：用显式模拟数据跑通设计、分析、评审与交付全链路，所有产出都保留演练身份。

例如，你可以这样对 Agent 说：

> 我想了解本市中小制造企业采用 AI 工具的障碍。先和我确认这次研究要支持什么决定，再带我完成问卷、抽样和现场方案。

> 这是 420 份已获授权并脱敏的企业问卷 CSV。先检查数据质量，和我讨论清洗与分析范围，确认后再计算并交付有来源的报告。

> 用过去 48 个月的门店销量做滚动回测，比较几种预测方法，预测未来 6 个月，并说明结果适合怎样使用。

## 先看产出

<p align="center">
  <img src="docs/assets/synthetic-report-preview.png" width="620" alt="mrp 生成的模拟调查演练报告第一页：页眉、正文和表格均在显眼位置标注模拟演练身份">
</p>

这是用当前 `2.1.2` 运行时执行 `mrp fixture --kind survey` 实际生成并定稿的模拟调查报告第一页。数据与发现全部是合成的，只用于展示交付形态，不能当作真实市场结论。

仓库内保留了[调查演练报告](examples/fixtures/regional-spice-ai/deliverables/report-simulated.docx)和[销量预测演练报告](examples/fixtures/spice-sales/deliverables/report-simulated.docx)；两套项目的完整输入、计划、结果、评审与布局报告都在 [examples/](examples/README.md)。

## 五分钟跑通

**准备环境。** 需要 Python ≥ 3.11、Pandoc、LibreOffice 和支持中文的字体。Windows 请先安装 [Pandoc](https://pandoc.org/installing.html) 与 [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/)，并确保它们在 `PATH` 中。

```bash
# Ubuntu / Debian
sudo apt-get update
sudo apt-get install -y pandoc libreoffice fonts-noto-cjk

# 用 pipx 隔离安装 CLI 与逐页布局验收依赖
pipx install "market-research-pipeline[layout]"
mrp doctor --format json
```

`doctor` 中的 `draft_ready` 与 `release_ready` 都为 `true`，说明计算、渲染和布局验收环境就绪。其他安装方式、版本要求和故障排查见[安装与宿主环境](docs/hosts/install-and-dependencies.md)。

> `[layout]` 只额外安装 PyMuPDF，它采用 GNU AGPL-3.0 或 Artifex 商业许可，与本项目的 Apache-2.0 不同。本项目不打包或再分发 PyMuPDF；不接受其许可可不安装 `[layout]`，改用不依赖它的计算或草稿功能。详见 [NOTICE](NOTICE)。

**运行一次完整演练。** 下面的命令不读取你的数据，也不需要 API Key；它会调用真实引擎走完整个调查并生成已定稿的合成项目：

```powershell
mrp fixture --kind survey --dir runs/demo-survey
mrp validate --dir runs/demo-survey
```

目标目录必须是新的或空的。成功后打开 `runs/demo-survey/deliverables/report-simulated.docx`，同目录还有研究设计、问卷和抽样／现场方案三份 DOCX。再看经典预测：

```powershell
mrp fixture --kind forecast --dir runs/demo-forecast
mrp validate --dir runs/demo-forecast
```

两套演练都使用显式合成数据，只用于教学、方法预试和验收；详见[演练示例](examples/README.md)。

## 用真实项目走一遍

在 Agent 中加载技能 bundle 后，直接用自然语言提出任务即可。没有真实数据时它会先和你确认边界，不会擅自编造；需要模拟时会走独立的演练轨。

自己动手也可以。下面是最短的“已有真实数据”入口：

```powershell
mrp init --dir runs/my-survey --title "我的调查" --mode analyze --profile professional
mrp resume --dir runs/my-survey
```

研究围绕六道决策门推进：**研究目的 → 研究设计 → 数据与处理 → 分析与预测 → 推断边界 → 发布**。`mrp resume` 会告诉你当前卡在哪道门、下一步该写什么。你起草并审阅决定，明确同意后才由 `mrp` 登记；`mrp analyze` 等执行命令只接受已确认且仍有效的计划。

从草稿 JSON、登记真实 CSV、清洗与分析，到报告与定稿的完整可复制流程，见[真实数据走查](docs/walkthrough.md)。让 Agent 主导时，它读取的是 [SKILL.md](SKILL.md)。

## 能力地图

| 阶段 | 能做什么 |
| --- | --- |
| 调查设计 | 明确决策用途、研究问题与停止条件；设计问卷题型、选项、路由与计分；制定抽样、配额、权重与现场方案 |
| 数据准备 | 登记 CSV／XLSX 与可选 SAV（需 `pyreadstat`）；生成默认隐藏原始值的画像与数据字典；去重、缺失处理、填补、范围清洗、反向计分与受限派生；保留完整来源链 |
| 统计与预测 | 15 种调查分析方法；11 种经典预测方法；显式结果状态，部分失败或全部失败都会如实披露 |
| 评审与交付 | 记录实质评审与修订、绑定可接受限制、从结果组合报告、渲染 DOCX、逐页布局验收、哈希绑定清单与原子定稿 |

**15 种分析方法**：描述统计、加权估计、独立样本 t 检验、配对 t 检验、Mann-Whitney U、Wilcoxon 符号秩、单因素方差分析、Kruskal-Wallis、卡方检验、相关、线性回归、Logistic 回归、信度、因子分析、K-means 聚类。

**11 种预测方法**：判断法、naive、季节 naive、drift、移动平均、SES、Holt、Holt-Winters、ARIMA、SARIMA、动态回归。回测与最终拟合使用同一规格；判断预测必须明示数值和依据，不伪装成统计模型。

## 诚实的边界

- **模拟永远不是证据。** 合成报告即使是 `finalized`，发布类别仍是 `rehearsal`，不能用于真实市场结论。
- **记录可核验，不等于研究正确。** 运行时检查哈希、依赖、计算结果与报告来源；研究设计、抽样代表性、模型前提、因果解释和评审独立性由人与评审方负责。
- **确认是协作协议。** 运行时记录谁在何时确认了什么，但不能验证对话中真的发生过同意；Agent 不得把记录当作默认授权。
- **它不是万能研究软件。** 不提供 SEM、conjoint、因果识别、自动多重性校正或通用机器学习，也不是任意 Word 排版器。v2 报告输出图描述符文本，不生成内嵌栅格图。
- **本地运行，不收遥测。** `mrp` 不需要 API Key、不调用 LLM、不访问网络，只写指定项目目录和系统临时目录。安装依赖需要联网；调用它的 Agent 宿主有自己的权限与联网政策，真实敏感数据是否适合交给该宿主由你判断。

数据隐私、贡献方向、渲染安全、方法范围和部署限制的完整说明见[能力、质量与安全边界](docs/limits.md)。

## 文档地图

| 想了解 | 从这里开始 |
| --- | --- |
| 安装、系统依赖、宿主环境与故障排查 | [安装与宿主环境](docs/hosts/install-and-dependencies.md) |
| 从真实 CSV 走到报告的可复制流程 | [真实数据走查](docs/walkthrough.md) |
| Agent 如何工作、完整 CLI、Schema 与退出码 | [协作协议 SKILL.md](SKILL.md) |
| 问卷、抽样、数据质量、分析方法、预测、评审与伦理规则 | [references/](references/) |
| 在 Codex／OpenCode 中加载 | [Codex 指南](docs/hosts/codex.md) · [OpenCode 指南](docs/hosts/opencode.md) |
| 合成演练项目与产出 | [演练示例](examples/README.md) |
| 能力、隐私、安全与质量边界 | [边界说明](docs/limits.md) |
| 版本变化 | [CHANGELOG.md](CHANGELOG.md) |

当前操作协议与大部分方法参考以中文撰写；[English overview](README.en.md) 提供完整的英文概览。公开指南目前覆盖 Codex 与 OpenCode 两个目标宿主，当前版本的宿主端重新验证仍待完成；其他宿主未验证。

## 许可证与参与

- 代码与文档采用 [Apache License 2.0](LICENSE)，再分发请遵守 [NOTICE](NOTICE)。
- 欢迎报告问题、改进文档、补充测试或评审统计与预测方法，先读 [CONTRIBUTING.md](CONTRIBUTING.md)。提交使用 Developer Certificate of Origin 签核，无需 CLA。
- 使用问题与可公开的错误报告见 [SUPPORT.md](SUPPORT.md)；请勿粘贴真实调查响应、个人信息或密钥。
- 安全问题按 [SECURITY.md](SECURITY.md) 私下报告。参与社区即表示同意遵守 [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md)。
- 项目采用维护者主导的治理，见 [GOVERNANCE.md](GOVERNANCE.md)；引用信息见 [CITATION.cff](CITATION.cff)。

贡献者可在检出目录安装开发依赖并运行校验：

```powershell
python -m pip install -e ".[dev,layout]"
python -B scripts/mrp.py validate --skill-dir .
python -B -m pytest -q tests
```

本检出运行时版本为 `2.1.2`，与 GitHub `main` 和 PyPI 的当前公开发行一致。从源码构建时产生的发行资产包括 `market_research_pipeline-2.1.2-py3-none-any.whl`、`market_research_pipeline-2.1.2.tar.gz` 和技能包 `market-research-pipeline-2.1.2.zip`；实际下载以 [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 上对应版本的资产与校验和为准。

如果这个项目帮你少编了一个数字，欢迎点个 Star，或分享你用它完成的调查。
