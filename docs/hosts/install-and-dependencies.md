# 安装、依赖与宿主环境（v2.1.2）

本页说明公开 v2.1.2 的安装渠道、运行依赖，以及哪些宿主有公开指南、哪些状态仍未验证。运行时、CLI 与宿主加载是三件事：**CLI 安装成功不等于某宿主已通过加载验证**。

## 1. 公开下载物

[GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest) 提供以下资产，并同时提供校验和与 SBOM；请按 Release 页给出的校验和核对下载内容，不要把第三方转存或同名包当作本发布物。

| 资产 | 用途 |
| --- | --- |
| `market_research_pipeline-2.1.2-py3-none-any.whl` | 推荐的隔离 CLI 安装包，包含 `mrp`、兼容入口 `mrp2` 与包内 Schema／模板 |
| `market_research_pipeline-2.1.2.tar.gz` | 源码分发包，供需要从源码构建或打包的场景 |
| `market-research-pipeline-2.1.2.zip` | 给支持技能目录的宿主 Agent 加载的运行时 bundle；不是系统的 CLI 安装器 |

PyPI 分发名计划为 `market-research-pipeline`，但**当前是否已上架以 Release 页和 PyPI 项目页为准**。确认可用后，可以在隔离环境安装 `pipx install market-research-pipeline`，或在已激活的虚拟环境里运行 `python -m pip install "market-research-pipeline[layout]"`。上架前请使用 Release wheel；不要集中把全局 Python 环境当作安装目标。

## 2. 环境前提与依赖矩阵

| 类别 | 要求 | 缺失后的行为 |
| --- | --- | --- |
| Python | ≥ 3.11 | 无法安装或运行；`mrp doctor` 检查最低版本 |
| 核心 Python 包（共 10 个） | `jsonschema`、`matplotlib`、`numpy`、`openpyxl`、`pandas`、`python-docx`、`scikit-learn`、`scipy`、`seaborn`、`statsmodels`；版本下限见发行包元数据 | 安装依赖时处理；核心缺失会由 `mrp doctor` 报告，退出码 6 |
| Pandoc | 建议 ≥ 3.1，在 PATH 中；可用 `MRP_PANDOC` 指定实际可执行文件 | 研究设计、抽样／现场方案和报告不能 `render`；问卷由 python-docx 生成，不依赖 Pandoc |
| LibreOffice headless | 可发现的 `soffice`／`libreoffice`；可用 `MRP_SOFFICE` 指定实际可执行文件 | 仍可能生成和查看 DOCX 草稿，但不能完成 `layout-check`，因此不能通过发布验收或 `finalize`；`doctor` 报 `release_ready=false` |
| PyMuPDF | 可选 `layout` extra（`PyMuPDF>=1.24`，导入名 `fitz`）；上游为 GNU AGPL-3.0 或 Artifex 商业许可 | 同上：影响逐页布局验收与定稿，不影响纯计算或部分草稿；本项目不打包该库，不安装 `[layout]` 即可避免引入这一可选依赖 |
| pyreadstat | 可选 `sav` extra，仅读取 SPSS `.sav` 时安装 | 缺失只影响 SAV 读取，核心功能不受影响 |
| 中文字体 | 能正确覆盖交付文档所用字符的字体，如 Noto CJK 系列 | 可能出现字形缺失或布局验收失败；字体和渲染器版本会影响 DOCX 呈现 |
| 开发工具 | `pytest`、`ruff`、`build`、`twine` 等 `dev` extra，详见 [CONTRIBUTING.md](../../CONTRIBUTING.md) | 与普通用户运行时无关 |

Pandoc 与 LibreOffice 是系统程序，不由 wheel 自动安装。Ubuntu／Debian 可参考：

```bash
sudo apt-get update
sudo apt-get install -y pandoc libreoffice fonts-noto-cjk
```

Windows 请从可信来源安装 Pandoc 与 LibreOffice。如果 `pandoc.exe`／`soffice.exe` 不在 PATH，分别用 `MRP_PANDOC`、`MRP_SOFFICE` 指向实际程序。PyMuPDF 与 pyreadstat 是 Python 包，分别通过 `[layout]` 与 `[sav]` extra 安装。其他操作系统请自行提供等价程序；本项目未对每个平台组合逐一验证，实际支持范围以发行说明和实际 `mrp doctor` 结果为准。

## 3. 用隔离环境安装 Release wheel

### venv（可控制 `layout` 等 extra）

PowerShell（Windows）：

```powershell
python -m venv .venv-mrp
.\.venv-mrp\Scripts\Activate.ps1
python -m pip install "C:\Users\you\Downloads\market_research_pipeline-2.1.2-py3-none-any.whl[layout]"
mrp --version
mrp doctor --format json
```

Linux／macOS：

```bash
python3 -m venv .venv-mrp
. .venv-mrp/bin/activate
python -m pip install "/home/you/Downloads/market_research_pipeline-2.1.2-py3-none-any.whl[layout]"
mrp --version
mrp doctor --format json
```

不需要逐页布局验收时可以省略 `[layout]`；读取 `.sav` 时再安装 `pyreadstat` 或使用额外依赖。这里把路径换成实际下载位置，命令中的 `/home/you` 等只是示例。

### pipx（让 CLI 使用独立环境）

```powershell
pipx install "C:\Users\you\Downloads\market_research_pipeline-2.1.2-py3-none-any.whl"
pipx inject market-research-pipeline "PyMuPDF>=1.24"
mrp --version
mrp doctor --format json
```

`pipx` 创建独立 venv 并把 `mrp` 暴露到 PATH；`inject` 为该环境补上布局验收依赖。PyPI 正式上线后，可改用 `pipx install "market-research-pipeline[layout]"`，但不要在上架前执行并假定成功。若 pipx 不在 PATH，按 pipx 官方文档初始化或改用 venv。

## 4. 供宿主 Agent 使用的技能 bundle

bundle 面向支持技能目录的宿主。下载 `market-research-pipeline-2.1.2.zip` 并核对校验和后解压，应得到一个 `market-research-pipeline/` 目录，其中至少包含：

```text
SKILL.md
README.md
README.en.md
CHANGELOG.md
LICENSE
NOTICE
bundle-manifest.json
references/
scripts/mrp.py
src/mrp/
```

`bundle-manifest.json` 记录版本与逐文件 SHA-256。运行时入口是 `<技能目录>/scripts/mrp.py`；不要假定用户项目目录里有运行时脚本。bundle 包含运行时源码与包内资源，但**不包含第三方 Python 包、Pandoc、LibreOffice、PyMuPDF 或字体**，因此仍需按上节准备解释器环境。

准备一个装有 Release wheel `[layout]` 依赖的隔离 venv 后，可以用该环境的 Python 直接运行 bundle，Windows 示例：

```powershell
.\.venv-mrp\Scripts\Activate.ps1
python -B "$env:USERPROFILE\.codex\skills\market-research-pipeline\scripts\mrp.py" validate --skill-dir "$env:USERPROFILE\.codex\skills\market-research-pipeline"
python -B "$env:USERPROFILE\.codex\skills\market-research-pipeline\scripts\mrp.py" doctor --format json
```

实际路径以宿主指南为准。如果宿主进程不继承已激活的 venv，请用该 venv 解释器的绝对路径调用，或确保其 PATH 中的 `mrp` 来自已安装的隔离环境。具体宿主目录与调用见 [Codex 指南](codex.md)、[OpenCode 指南](opencode.md)。

`validate --skill-dir` 是结构自检：检查 frontmatter、13 篇运行参考、全部已注册 CLI 命令说明、包内 Schema／参考模板、入口与 Python 语法。返回 `status:"ok"` 说明包结构自洽，**不证明所有数值测试、外部工具或宿主加载已通过**。

## 5. 宿主支持状态

| 宿主 | 是否有公开指南 | v2.1.2 验证状态 |
| --- | --- | --- |
| Codex | 有：[codex.md](codex.md) | 目标宿主；当前发布的宿主端重新验证仍待完成 |
| OpenCode | 有：[opencode.md](opencode.md) | 目标宿主；当前发布的宿主端重新验证仍待完成 |
| DSH | 无 | 未验证 |
| Claude Code | 无 | 未验证 |
| 其他宿主 | 无 | 未验证 |

目前公开文档只覆盖 Codex 与 OpenCode 两个目标宿主，不能据此推断其他宿主或旧协议版本的行为。CLI 本身的安装与数值／文件测试也不能替代宿主发现、加载和端到端调用的实测；本发布不声称尚未执行的宿主验收已经通过。历史验证材料不属于当前公开使用指南，也不作为 v2.1.2 兼容性背书。

## 6. 自检与常见问题

```powershell
mrp --version
mrp doctor --format json
mrp resume --dir runs/my-survey
```

- `mrp doctor` 是环境自检：报告 Python、核心包、外部工具、目标目录写权限、内嵌资源及 `draft_ready`／`release_ready`。缺发布工具时应先修复环境，不要声称已通过布局验收或定稿。
- `mrp resume --dir` 用于查看当前项目状态与下一步建议；`mrp validate --dir` 是完整性与发布闭合验收，未定稿项目可能按设计返回非零。
- 缺少 `pandoc` 主要影响渲染；缺少 LibreOffice 或 PyMuPDF 影响逐页布局验收。不要用其他程序的转换结果冒充 `mrp layout-check` 的产物。
- 真实调查数据可能含个人信息或商业机密。不要发到公开 issue；复现问题时按 [SUPPORT.md](../../SUPPORT.md) 使用最小合成样例并移除本机用户名、绝对路径、密钥与原始响应。

## 7. 从源码安装与打包（贡献者）

在已阅读 [CONTRIBUTING.md](../../CONTRIBUTING.md) 后，从干净检出安装开发依赖：

```powershell
python -m pip install -e ".[dev,layout]"
mrp --version
```

构建 bundle 目录与确定性 ZIP（输出路径须在仓库之外或忽略目录）：

```powershell
python -B scripts/build_skill_bundle.py --output dist/market-research-pipeline --archive dist/market-research-pipeline-2.1.2.zip
```

贡献者测试命令、性能较长的布局测试和提交要求见 [CONTRIBUTING.md](../../CONTRIBUTING.md)；发布资产、校验和与 SBOM 由维护流程生成，不要手工改写已发布的校验和或虚构测试结果。
