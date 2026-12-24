<div align="center">

# market-research-pipeline

**Market research your AI can show its work on.**

A survey workflow for AI agents, from research design to reproducible DOCX.

[![CI](https://github.com/Karuisawa-Mrs/market-research-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/Karuisawa-Mrs/market-research-pipeline/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/market-research-pipeline.svg)](https://pypi.org/project/market-research-pipeline/)
[![Python](https://img.shields.io/badge/Python-3.11+-3776AB.svg)](https://www.python.org/)
[![License](https://img.shields.io/badge/License-Apache--2.0-blue.svg)](LICENSE)

[See real output](#see-what-you-get) · [Quick start](#five-minute-start) · [中文完整说明](README.md)

</div>

AI can write a very convincing market report. It can also invent the numbers behind it. Market Research Pipeline (`mrp`) gives agents a structured way to do market and social survey work, and gives you a local runtime that checks what they actually did.

It is two things: a collaboration protocol for AI agents in [SKILL.md](SKILL.md), and a deterministic command-line runtime, `mrp`. **The agent clarifies the problem with you, drafts decisions and explains results. The runtime validates, computes, records provenance, composes reports and checks deliverables.**

You still own the research judgment. The runtime will not tell you whether your questionnaire is valid, your sample is representative or your conclusion is justified.

## Why not just prompt an AI?

| A prompt alone | Market Research Pipeline |
| --- | --- |
| The model writes numbers directly into prose, with no reliable trail | Values, tables, sources and limitations in a report come from valid runtime artifacts; the agent writes interpretation only |
| With no data, the model tends to produce a plausible answer anyway | Real and simulated data live on separate tracks; synthetic reports stay labeled as rehearsal even after finalization |
| Plans change silently and old and new results get mixed | Plans are validated, confirmed, versioned and executed; changing an input or plan invalidates downstream results and reviews |
| Review is a formality, and fixes are hard to verify | Reviews bind to an artifact snapshot; blockers need evidence-backed revisions or explicitly accepted limitations |
| Exporting a Word file is the finish line | The runtime renders DOCX, checks every page's layout, closes the manifest, and only then permits finalization |

## What you can do with it

- **Design a survey from scratch.** Turn a decision into research questions, questionnaire items, sampling and fieldwork plans, delivered as separate DOCX files.
- **Analyze survey data you already have.** Register CSV, XLSX or SAV files, inspect quality, confirm cleaning rules, run descriptive, reliability, regression and group-comparison methods, then deliver a sourced report.
- **Forecast a market series.** Backtest baselines against exponential smoothing, ARIMA, SARIMA and dynamic regression, and deliver forecasts with intervals.
- **Rehearse when you have no real data.** Run the full design-to-delivery workflow on explicitly synthetic data, with rehearsal status preserved throughout.

For example, ask your agent:

> I want to understand what keeps small manufacturers here from adopting AI tools. First help me define the decision this study should support, then work through the questionnaire, sampling and fieldwork plan with me.

> Here are 420 de-identified, authorized survey responses. Check the data first, discuss cleaning and analysis choices with me, and only compute and write the sourced report after I confirm.

> Backtest several forecasting methods on the last 48 months of store sales, forecast the next 6 months, and explain what the results can and cannot support.

## See what you get

<p align="center">
  <img src="docs/assets/synthetic-report-preview.png" width="620" alt="First page of an mrp synthetic survey rehearsal report, visibly labeled as a simulation in the header and body">
</p>

This is the first page of a synthetic survey report actually generated and finalized by `mrp fixture --kind survey` with the current `2.1.2` runtime. Every respondent and finding is synthetic; it demonstrates the deliverable, not a market result.

The repository keeps both the [survey rehearsal report](examples/fixtures/regional-spice-ai/deliverables/report-simulated.docx) and the [forecasting rehearsal report](examples/fixtures/spice-sales/deliverables/report-simulated.docx). Inputs, plans, results, reviews and layout reports for both are in [examples/](examples/README.md).

## Five-minute start

**Prerequisites.** Python 3.11 or newer, Pandoc, LibreOffice and fonts with CJK coverage. On Windows, install [Pandoc](https://pandoc.org/installing.html) and [LibreOffice](https://www.libreoffice.org/download/download-libreoffice/) and make sure both are on `PATH`.

```bash
# Ubuntu / Debian
sudo apt-get update
sudo apt-get install -y pandoc libreoffice fonts-noto-cjk

# Install the CLI and page-layout validation dependencies in an isolated environment
pipx install "market-research-pipeline[layout]"
mrp doctor --format json
```

When both `draft_ready` and `release_ready` are `true`, the computation, rendering and layout toolchain is ready. Other installation options and troubleshooting are in the [installation guide](docs/hosts/install-and-dependencies.md).

> The optional `[layout]` extra installs PyMuPDF, which is licensed under GNU AGPL-3.0 or an Artifex commercial license, not this project's Apache-2.0. The project does not bundle or redistribute PyMuPDF. If those terms do not work for you, omit `[layout]` and use computation or draft features that do not need it. See [NOTICE](NOTICE).

**Run a complete rehearsal.** These commands read none of your data and need no API key. They call the real engine to produce a finalized synthetic survey project:

```powershell
mrp fixture --kind survey --dir runs/demo-survey
mrp validate --dir runs/demo-survey
```

The target directory must be new or empty. Open `runs/demo-survey/deliverables/report-simulated.docx`; the same folder also holds research-design, questionnaire and sampling/fieldwork DOCX files. For a monthly forecasting rehearsal:

```powershell
mrp fixture --kind forecast --dir runs/demo-forecast
mrp validate --dir runs/demo-forecast
```

Both fixtures use explicit synthetic data for teaching, method pretesting and acceptance only. More in [examples](examples/README.md).

## Starting a real project

Load the skill bundle in an agent and describe your task in natural language. The agent will clarify the decision with you before proposing plans, and will not fabricate data to fill a gap.

Or start from existing survey data yourself:

```powershell
mrp init --dir runs/my-survey --title "My survey" --mode analyze --profile professional
mrp resume --dir runs/my-survey
```

Work moves through six decision gates: **purpose → design → data → method → inference → release**. `mrp resume` shows which gate is waiting and what to prepare next. Drafts belong to you and the agent; decisions and plans become active only after explicit user confirmation. Execution commands accept only confirmed plans that are still valid.

The [real-data walkthrough](docs/walkthrough.md) gives copyable JSON drafts and every command from registration to finalization (in Chinese). The full agent protocol is [SKILL.md](SKILL.md).

## What is inside

| Area | Capabilities |
| --- | --- |
| Survey design | Decision-purpose clarification, questionnaire items scoring and routing, sampling and quotas, fieldwork plans |
| Data preparation | CSV, XLSX and optional SAV via `pyreadstat`; profiles that hide raw values by default; data dictionaries; deduplication, missing-value handling, imputation, range checks, reverse scoring and constrained derivation with full lineage |
| Analysis and forecasting | 15 survey analysis methods and 11 classical forecasting methods, with explicit succeeded, partial and failed result states |
| Review and delivery | Snapshot-bound substantive review, revisions and accepted limitations, report composition, DOCX rendering, per-page layout checks, hash-bound manifests and atomic finalization |

**Analysis methods:** descriptive statistics, weighted estimates, independent and paired t-tests, Mann-Whitney U, Wilcoxon signed-rank, one-way ANOVA, Kruskal-Wallis, chi-square, correlation, linear regression, logistic regression, reliability, factor analysis and K-means clustering.

**Forecasting methods:** judgmental, naive, seasonal naive, drift, moving average, simple exponential smoothing, Holt, Holt-Winters, ARIMA, SARIMA and dynamic regression. Backtests and final fits use the same specification. A judgmental forecast must state its values and basis and is not presented as a statistical model.

## Honest boundaries

- **Simulation is never evidence.** A finalized rehearsal remains class `rehearsal` and cannot support real market conclusions.
- **Verifiable records do not make research correct.** The runtime checks hashes, dependencies, computed outputs and report provenance. Research design, sampling, model assumptions, causal interpretation and reviewer independence remain human and professional responsibilities.
- **Confirmation is a protocol, not verified consent.** The runtime records who confirmed what and when, but cannot verify that a conversation took place. An agent must never treat a record as standing authorization.
- **It is not every research tool.** No SEM, conjoint analysis, causal identification, automatic multiplicity correction or general machine learning. It is not a general Word formatter. v2 reports emit figure descriptors as text, not embedded raster images.
- **Local by design, no telemetry.** `mrp` needs no API key, calls no LLM, makes no network requests, and writes only to your project directory and system temporary files. Installing dependencies needs network access. The agent host you use has its own permissions and network policy; decide accordingly before giving it sensitive data.

See [scope, quality and security boundaries](docs/limits.md) for privacy, rendering safety and deployment details.

## Documentation

| Topic | Start here |
| --- | --- |
| Installation, dependencies and troubleshooting | [Installation and host environment](docs/hosts/install-and-dependencies.md) |
| Copyable workflow from a real survey CSV to a report | [Real-data walkthrough](docs/walkthrough.md) |
| Agent protocol, full CLI surface, schemas and exit codes | [SKILL.md](SKILL.md) |
| Questionnaire, sampling, quality, analysis, forecasting, review and ethics references | [references/](references/) |
| Loading in Codex or OpenCode | [Codex guide](docs/hosts/codex.md) · [OpenCode guide](docs/hosts/opencode.md) |
| Synthetic example projects | [Examples](examples/README.md) |
| Capability, privacy and security boundaries | [Limits](docs/limits.md) |
| Changes | [CHANGELOG.md](CHANGELOG.md) |

The agent protocol, host guides and most reference material are currently written in Chinese. Codex and OpenCode are the two documented target hosts; revalidation of both on the current release is still pending, and other hosts are unverified.

## Contributing

- Code and documentation are licensed under [Apache License 2.0](LICENSE); redistribution must follow [NOTICE](NOTICE).
- Issues, documentation, tests and review of statistical or forecasting methods are welcome. Read [CONTRIBUTING.md](CONTRIBUTING.md) first. Commits use Developer Certificate of Origin sign-off; no CLA is required.
- Usage questions and public bug reports go through [SUPPORT.md](SUPPORT.md). Never post real survey responses, personal data or credentials.
- Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md). Participation is governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) and [GOVERNANCE.md](GOVERNANCE.md).

Released versions and downloadable assets are listed on [PyPI](https://pypi.org/project/market-research-pipeline/) and [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest). Run `mrp --version` to check what you installed.

If this helps you ship research with fewer invented numbers, consider starring the repository or sharing what you built with it.
