# 安装与宿主环境

`mrp` 是一个本地命令行运行时。你可以只安装它来跑演练、计算和生成文档，也可以把技能包交给 AI Agent 来主导整个调查流程。这两件事的安装方式不同，环境是否就绪以 `mrp doctor` 为准。

- **PyPI** 已发布 `market-research-pipeline`。下面的命令不固定版本，会自动取得最新稳定版；用 `mrp --version` 查看实际安装版本。
- **本源码检出**的运行时版本为 `2.1.2`，发布校验和本地构建资产名也使用该版本。其他版本记录见 [CHANGELOG](../../CHANGELOG.md)，公开下载以 [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 为准。

## 推荐：用 pipx 安装

`pipx` 把 CLI 放在独立虚拟环境并把 `mrp` 加入 `PATH`，不会污染系统 Python。先按 [pipx 官方说明](https://pipx.pypa.io/stable/installation/) 安装并运行 `pipx ensurepath`，然后：

```powershell
pipx install "market-research-pipeline[layout]"
mrp --version
mrp doctor --format json
```

`[layout]` 增加逐页布局验收所需的 PyMuPDF。不需要发布级验收时可省略，之后也可以 `pipx inject market-research-pipeline "PyMuPDF>=1.24"` 补装。读取 SPSS `.sav` 时另装 `pyreadstat`，或用 `[sav]` extra，或在 venv 中安装 `"market-research-pipeline[layout,sav]"`。

> **许可提示：** PyMuPDF 采用 GNU AGPL-3.0 或 Artifex 商业许可，与本项目的 Apache-2.0 不同。本项目不打包或再分发 PyMuPDF；是否安装以及如何遵守其许可由你决定。不接受时不要安装 `[layout]`，可继续使用不依赖它的计算与草稿功能。完整声明见 [NOTICE](../../NOTICE)。

### 用 venv 或固定版本

需要精确控制 Python 解释器或依赖版本时，在希望放置环境的目录执行：

```powershell
# Windows PowerShell
python -m venv .venv-mrp
.\.venv-mrp\Scripts\Activate.ps1
python -m pip install "market-research-pipeline[layout]"
mrp --version
```

```bash
# Linux / macOS
python3 -m venv .venv-mrp
. .venv-mrp/bin/activate
python -m pip install "market-research-pipeline[layout]"
mrp --version
```

固定版本可写 `"market-research-pipeline[layout]==X.Y.Z"`。离线或需要校验和时，从 [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 下载对应版本的 wheel 与 `SHA256SUMS`，先核对再安装，例如 `python -m pip install "X:\downloads\market_research_pipeline-<version>-py3-none-any.whl[layout]"`。不要把来源不明的同名包当作本发布物。

## 环境要求

| 组件 | 要求 | 缺少会怎样 |
| --- | --- | --- |
| Python | ≥ 3.11 | 无法安装或运行；`doctor` 会检查 |
| 核心 Python 包 | 安装运行时自动取得：`jsonschema`、`numpy`、`pandas`、`scipy`、`statsmodels`、`scikit-learn`、`matplotlib`、`seaborn`、`python-docx`、`openpyxl` | 核心缺失由 `doctor` 报告，退出码 6 |
| Pandoc | 建议 ≥ 3.1，在 `PATH` 中；可用 `MRP_PANDOC` 指向可执行文件 | 研究设计、抽样／现场方案和报告不能渲染；问卷由 python-docx 生成 |
| LibreOffice | 可发现的 `soffice`／`libreoffice`；可用 `MRP_SOFFICE` 指定 | 仍可能生成和查看 DOCX 草稿，但不能 `layout-check`，也不能 `finalize` |
| PyMuPDF | `[layout]` extra；上游为 AGPL-3.0 或商业许可 | 同上，影响逐页验收与定稿，不影响纯计算或部分草稿 |
| `pyreadstat` | 可选 `sav` extra，仅读 `.sav` | 只影响 SAV 读取 |
| 中文字体 | 覆盖交付文档字符的字体，如 Noto CJK 系列 | 可能出现缺字或布局验收失败 |

Pandoc、LibreOffice 和字体是系统软件，wheel 与 bundle 都不会自动安装它们。Ubuntu／Debian 可运行：

```bash
sudo apt-get update
sudo apt-get install -y pandoc libreoffice fonts-noto-cjk
```

Windows 请从可信来源安装 [Pandoc](https://pandoc.org/installing.html) 与 [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/)，必要时设置：

```powershell
$env:MRP_PANDOC = "C:\Program Files\Pandoc\pandoc.exe"
$env:MRP_SOFFICE = "C:\Program Files\LibreOffice\program\soffice.exe"
```

macOS 与其他系统请提供等价程序。字体和渲染器版本会影响 DOCX 呈现，环境实际是否齐全以 `mrp doctor --format json` 的 `draft_ready`、`release_ready` 与 `failures` 为准。

## 给 Agent 安装技能包

技能 bundle 是给支持技能目录的宿主读取的，不是系统 CLI 安装器。从 [Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 下载对应版本的技能包 ZIP，核对校验和并解压。本检出 `2.1.2` 的构建输出名为 `market-research-pipeline-2.1.2.zip`，wheel 为 `market_research_pipeline-2.1.2-py3-none-any.whl`，源码包为 `market_research_pipeline-2.1.2.tar.gz`；最新发行页可能提供更高版本，按页面上对应版本名选择即可。

解压后根目录为 `market-research-pipeline/`，直接包含 `SKILL.md`、`README.md`、`README.en.md`、`CHANGELOG.md`、`LICENSE`、`NOTICE`、`references/`、`scripts/mrp.py`、`src/mrp/` 与 `bundle-manifest.json`。**bundle 自带运行时源码，但不自带第三方 Python 包、Pandoc、LibreOffice、PyMuPDF 或字体。** 推荐先按上文创建装有 `[layout]` 依赖的 venv，再让宿主使用这个环境里的解释器。

用该环境的 Python 可以独立自检 bundle：

```powershell
python -B "<技能目录>\scripts\mrp.py" validate --skill-dir "<技能目录>"
python -B "<技能目录>\scripts\mrp.py" doctor --format json
```

`validate --skill-dir` 只检查 frontmatter、13 篇参考、已注册命令说明、包内 Schema／模板、入口与 Python 语法是否自洽。返回 `status:"ok"` 不表示长期运行测试、外部工具或宿主加载已经通过。

### 宿主支持状态

| 宿主 | 指南 | 当前版本验证状态 |
| --- | --- | --- |
| Codex | [codex.md](codex.md) | 已公开安装与调用说明；宿主端重新验证待完成 |
| OpenCode | [opencode.md](opencode.md) | 已公开安装与调用说明；宿主端重新验证待完成 |
| DSH、Claude Code 及其他 | 暂无 | 未验证 |

具体目录、解压命令与调用示例见各宿主指南。若宿主进程不继承已激活的 venv，请给它该 venv 中 Python 的绝对路径，或确保宿主的 `PATH` 能找到正确环境里的 `mrp`。

## 常见问题

- **`doctor` 说缺工具。** 先确认 Pandoc 在 `PATH` 或设置 `MRP_PANDOC`，LibreOffice 可被发现或设置 `MRP_SOFFICE`，`[layout]` 已装进当前使用的虚拟环境。缺发布依赖时可以完成部分草稿，但不要声称布局验收或定稿通过。
- **`validate --dir` 退出非零。** 它是完整性与发布闭合验收，未定稿项目可能按设计不通过；看进度用 `mrp resume --dir <project>`。
- **从源码开发。** 在检出的仓库根目录运行 `python -m pip install -e ".[dev,layout]"`，测试与提交要求见 [CONTRIBUTING.md](../../CONTRIBUTING.md)。
- **构建自有发行物。** 打包命令与贡献者测试见 [CONTRIBUTING.md](../../CONTRIBUTING.md)；不要手改已发布资产的校验和或伪造测试记录。

真实调查数据可能包含个人信息或商业机密。遇到问题时使用最小合成样例复现，移除真实响应、密钥与本机绝对路径；漏洞按 [SECURITY.md](../../SECURITY.md) 私下报告。
