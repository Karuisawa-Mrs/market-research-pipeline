# 在 OpenCode 中使用（v2.1.2）

> **支持状态：OpenCode 是公开文档面向的目标宿主之一；v2.1.2 的宿主端重新验证仍待完成。** 本页说明安装与预期用法，不表示当前发布已通过 OpenCode 加载或端到端实测。CLI 自检通过也不能替代宿主验收。其他宿主（包括 DSH、Claude Code）未验证。

## 安装

从 [v2.1.2 Release](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 下载 `market-research-pipeline-2.1.2.zip`，用 Release 页提供的校验和核对文件。压缩包根目录为 `market-research-pipeline/`，包含 `SKILL.md`、`README.md`、`README.en.md`、`CHANGELOG.md`、`LICENSE`、`NOTICE`、`references/`、`scripts/mrp.py`、`src/mrp/` 与 `bundle-manifest.json`。

1. 准备运行时环境。bundle 不自带第三方 Python 包或渲染器；按 [安装与依赖说明](install-and-dependencies.md) 创建隔离 venv 并安装 Release wheel 的 `[layout]` 依赖，或安装等价的 pipx 环境。确认所用解释器来自该隔离环境（其 `mrp --version` 为 2.1.2），依赖是否齐全再由 `doctor` 检查。
2. 把整个 bundle 解压到 OpenCode 能发现的技能目录。优先用户级；也可以按宿主规则放到项目级 `.opencode/skills/market-research-pipeline`。具体发现规则以所用 OpenCode 版本为准。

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

解压后技能目录应为 `%USERPROFILE%\.config\opencode\skills\market-research-pipeline`（Linux／macOS 为 `~/.config/opencode/skills/market-research-pipeline`），其下直接有 `SKILL.md` 与 `bundle-manifest.json`。项目级安装则位于项目根下 `.opencode/skills/market-research-pipeline`。如果多个已发现目录有同名技能，先确认实际加载位置；升级时整目录替换并保留自己的备份，不要让旧副本混用。不要使用旧入口 `mrp_core`、旧 `interact` 子命令或 v1 打包目录结构。

3. 用准备好的隔离环境解释器自检。激活 venv 后，Windows 用户级示例：

```powershell
python -B "$env:USERPROFILE\.config\opencode\skills\market-research-pipeline\scripts\mrp.py" validate --skill-dir "$env:USERPROFILE\.config\opencode\skills\market-research-pipeline"
python -B "$env:USERPROFILE\.config\opencode\skills\market-research-pipeline\scripts\mrp.py" doctor --format json
```

其他安装位置请替换路径；Linux／macOS 用同一个 venv 的 `python` 调用相应 `scripts/mrp.py`。如果宿主进程不继承激活环境，请使用该 venv 解释器的绝对路径，或确保宿主所用 PATH 中的 `mrp` 来自正确安装的隔离环境。`validate --skill-dir` 返回 `status:"ok"` 只说明包结构与资源自洽；它不执行 OpenCode 加载验证。

## 调用

在 OpenCode 中让宿主使用 `market-research-pipeline` 技能，并用自然语言给出任务，例如：

```text
$market-research-pipeline 我只有主题：本市中小制造企业对数字化工具的使用与障碍。请先明确研究和决策边界，再带我完成设计、问卷与抽样方案；没有真实数据时不要编造，可说明独立的模拟演练路径。
```

```text
$market-research-pipeline 这是已获授权并脱敏的 420 份已回收企业问卷 CSV。请先和我确认来源、用途与数据边界，登记数据并检查质量，再讨论清洗、分析与推断范围。每一步确认前先给我审阅草稿；得到我明确同意后才登记，不做超出数据的结论。
```

技能面向**市场／社会调查及其分析预测**。一般 Word 排版、非市场报告评审、通用预测或机器学习竞赛不属于本协议。研究澄清围绕会改变决定的关键未知项进行，没有固定访谈轮数，也没有固定两轮评审；不要向用户承诺必须回答几轮。

## 运行时与状态纪律

- 加载后使用该技能目录下的 `scripts/mrp.py`，或使用已安装到隔离环境的 `mrp`。不要假定用户项目目录内有运行时脚本。`mrp2` 只是安装后的过渡兼容入口。
- 每个项目命令显式传 `--dir <项目目录>`，不是状态文件路径。初始化用 `mrp init`，恢复用 `mrp resume --dir <project>`；写操作只经 `mrp` 命令，不手写或修改受管项目状态、计划、输入、结果、评审文件或 DOCX。Agent 只写草稿，再由 `gate confirm`、`plan submit`／`plan confirm`、`unknown open/answer/waive`、`review submit/revise/recheck`、`report compose` 等进入受管区。
- 命令 stdout 是单个 JSON 信封；失败读 `error.code/object/reason/fix/next_command/details`，按退出码区分输入错误（2）、状态／证据冲突（3）、执行部分或失败（4）、验收失败（5）、依赖或环境失败（6）。按错误建议修正来源、草稿或环境，不要手改状态绕过。
- **先确认后登记。** 只有用户明确同意后才写入决策确认、计划确认、未知项跳过、accepted limitation 与发布定稿。决策文件不要预填确认人或时间；`mrp plan submit` 只登记为 `proposed`，不等于用户批准；只有实际确认后运行的 `mrp plan confirm` 才绑定确认记录。运行时不能验证对话中确实发生过同意。
- **真实与模拟分轨。** `mrp inspect --origin real|simulated|unknown` 要求调用者如实声明来源；`real` 不是运行时对真实性或代表性的认证。没有真实数据时先说明限制，只有用户同意才走独立模拟演练：确认问卷、抽样和模拟计划后由 `mrp simulate` 生成带逐行标记与审计的数据。`release_class` 保持 `rehearsal`、报告为 `report-simulated.docx`，不得写成真实市场发现。外部自带 simulated 标记但没有审计的数据只能查看，不能进入分析轨。
- **报告事实由运行时组合。** Agent 写研究解释与带受限 token 的 `narrative.md`，不手写数字、估计、区间、表格或来源；经 `mrp report compose`、`report check`、`render`、`layout-check`、`finalize` 形成可复现 DOCX 与 manifest。用户确认 release 后才请求定稿。
- 研究质量、抽样与模型前提、审核独立性和限制的诚实性由人和评审方负责。运行时只记录决定、计算与验收事实；不要把 `finalized`、哈希一致或退出码 0 说成对真实性的独立认证。

本技能不需要插件、钩子、联网服务或平台专用斜杠命令；运行时无网络访问、不调用 LLM。依赖与故障排查见 [安装与依赖说明](install-and-dependencies.md)。整体入口见 [README](../../README.md)，完整操作协议见 [SKILL.md](../../SKILL.md)。
