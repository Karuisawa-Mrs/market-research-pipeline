# 在 OpenCode 中使用

> **支持状态：** OpenCode 是公开文档覆盖的目标宿主之一。CLI、技能包和结构自检可以独立验证，但当前发行的 OpenCode 宿主端加载与端到端重测仍待完成；本页是安装与预期用法，不代表已通过宿主验收。其他宿主（包括 DSH、Claude Code）未验证。

## 1. 先准备运行时

`mrp` 负责真正的计算、登记和渲染，OpenCode 只加载技能说明并调用它。最小安装：

```powershell
pipx install "market-research-pipeline[layout]"
mrp doctor --format json
```

Pandoc、LibreOffice 与中文字体的准备方式见[安装与宿主环境](install-and-dependencies.md)。`doctor` 至少应让 `draft_ready` 为 `true`；要做布局验收与定稿，还需要 `release_ready` 为 `true`。

## 2. 安装技能包

从 [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 下载技能包 ZIP 与 `SHA256SUMS`，核对后解压到 OpenCode 能发现的技能目录。下面以 `2.1.2` 为例，实际文件名换成你下载的版本即可。

Windows PowerShell（用户级）：

```powershell
$skills = "$env:USERPROFILE\.config\opencode\skills"
New-Item -ItemType Directory -Force -Path $skills | Out-Null
Expand-Archive -LiteralPath "$env:USERPROFILE\Downloads\market-research-pipeline-2.1.2.zip" -DestinationPath $skills
```

Linux／macOS（用户级）：

```bash
mkdir -p ~/.config/opencode/skills
unzip ~/Downloads/market-research-pipeline-2.1.2.zip -d ~/.config/opencode/skills
```

用户级技能目录应为 `~/.config/opencode/skills/market-research-pipeline/`（Windows 下在 `%USERPROFILE%` 之下），其下直接有 `SKILL.md` 与 `bundle-manifest.json`。项目级安装可放到项目根下的 `.opencode/skills/market-research-pipeline/`。具体发现规则以所用 OpenCode 版本为准；升级时替换整个同名目录并保留备份，避免多个副本混用。

bundle 不包含第三方 Python 包或系统渲染器。请用装有 `[layout]` 依赖的虚拟环境解释器自检。Windows 用户级安装示例：

```powershell
$skill = "$env:USERPROFILE\.config\opencode\skills\market-research-pipeline"
python -B "$skill\scripts\mrp.py" validate --skill-dir "$skill"
python -B "$skill\scripts\mrp.py" doctor --format json
```

其他安装位置替换路径即可；Linux／macOS 用同一 venv 的 `python` 调用相应 `scripts/mrp.py`。若 OpenCode 不继承已激活环境，给它 venv 中 Python 的绝对路径，或确保其 `PATH` 里的 `mrp` 来自正确环境。`validate --skill-dir` 返回 `status:"ok"` 只说明包结构自洽，不执行 OpenCode 加载验证。

## 3. 开始一次调查

在 OpenCode 中让宿主使用 `market-research-pipeline` 技能，再用自然语言描述真实任务。可以从研究主题开始：

```text
使用 market-research-pipeline 技能。我想研究本市中小制造企业对数字化工具的使用与障碍。请先和我确认这次研究要支持什么决定、结论不能说到哪里，再带我完成研究设计、问卷和抽样方案。没有真实数据时不要编造，可以先说明模拟演练路径。
```

也可以带着数据中途接入：

```text
使用 market-research-pipeline 技能。这是已获授权并脱敏的 420 份企业问卷 CSV。请先登记并检查数据，和我讨论清洗规则、分析方法和推断边界；每份决定先给我看草稿，得到我明确同意后再登记，最后交付有来源的报告。
```

它会先恢复项目状态或建立新项目，围绕真正会改变决定的问题与你澄清，再把决定和计划写进草稿。你确认的范围只覆盖当时展示过的内容；执行后的推断边界、接受的限制和发布决定需要分别确认。

## 4. 使用时需要知道的几件事

- **技能是协议，运行时是 `mrp`。** 加载后通常由技能自动调用 `mrp`；也可在项目目录里用 `mrp resume --dir <project>` 查看当前阻塞与下一步。`mrp2` 是兼容入口，新脚本请用 `mrp`。
- **受管文件不要手改。** 你和 Agent 只改 `drafts/`。登记确认、提交或确认计划、清洗、执行、评审与定稿都经运行时写入，失败时按返回的 `fix` 和 `next_actions` 处理。
- **数值和来源由运行时生成。** Agent 写解释与 `[[v:…]]` 等受控 token，不手抄结果，也不直接生成最终 DOCX。
- **模拟永远是演练。** 没有真实数据时，只有你明确同意才走显式模拟；数据逐行标记，报告文件名带 `-simulated`，即使定稿也不能当真实发现。
- **运行时不需要模型 API Key。** `mrp` 本地执行，不访问网络、不调用 LLM、不收集遥测；你的数据由 OpenCode 宿主及本地项目目录管理，宿主自身如何联网取决于其配置与政策。

完整操作契约见 [SKILL.md](../../SKILL.md)，数据与安全边界见[能力、质量与安全边界](../limits.md)。遇到问题时，先读命令返回的 JSON 错误，再运行 `mrp resume --dir <project>` 或 `mrp doctor`。
