# market-research-pipeline

**English overview** | [简体中文完整说明](README.md)

Market Research Pipeline is a collaboration protocol for AI agents and a local runtime, `mrp`, for market and social survey work. It connects research purpose, questionnaire and sampling design, real or explicitly simulated data, statistical analysis, classical forecasting, substantive review, and reproducible DOCX delivery in one auditable evidence chain.

Current public release: **v2.1.2**, licensed under the [Apache License 2.0](LICENSE); attribution notices are in [NOTICE](NOTICE).

This page is an English overview. The detailed protocol, host guides, and most reference material are currently written in Chinese.

## Who it is for

It is for researchers, consultants, analysts, and educators who want an AI agent to help with survey design, analysis of real survey data, market forecasting, or evidence-backed reports. The human and agent remain responsible for research judgment and conclusions. The runtime performs deterministic validation, computation, registration, provenance checks, report composition, and layout acceptance.

It is not an autonomous research system, a general-purpose machine-learning platform, an arbitrary Word formatter, or a way to present synthetic results as real market evidence.

## Boundaries first

- **Simulated means rehearsal.** Synthetic data is generated under a confirmed plan and marked row by row. Its release class stays `rehearsal`, its report is `report-simulated.docx`, and even a `finalized` rehearsal project is not evidence about real firms, consumers, sales, or markets.
- **Verifiable records are not proof of good research.** Hashes, dependency checks, confirmed plans, result status, report-number provenance, and layout reports are machine-checkable. Questionnaire validity, sampling defensibility, model assumptions, causal claims, reviewer independence, and honest interpretation remain human and professional responsibilities.
- **Confirmation is a protocol, not verified consent.** An agent may record a decision, plan confirmation, skipped unknown, accepted limitation, or release only after the user explicitly agrees. The runtime records `confirmed_by` and `confirmed_at`; it cannot verify that consent occurred. A record must never be used to justify assuming consent.
- **The method set is bounded.** The runtime covers registered descriptive and weighted summaries, group comparisons and nonparametric tests, chi-square association, correlation, linear and logistic regression, reliability, factor analysis, clustering, and 11 classical forecasting methods. It does not offer SEM, conjoint analysis, causal identification, automatic multiplicity correction, or general machine learning. A judgmental forecast must state its values and basis and is not a statistical interval.
- **Rendering has real dependencies and safety limits.** Python ≥ 3.11 is required. DOCX rendering and page-level layout checks additionally use Pandoc, LibreOffice, PyMuPDF, and suitable CJK fonts. Without release-validation dependencies some draft work may remain possible, but `layout-check` and `finalize` cannot pass. Run `mrp doctor` for the actual environment. Markdown is inspected before it reaches Pandoc: only allowed raster images are embedded as self-contained data, active raw content is refused or removed, hyperlinks are restricted to safe web/mail schemes, and input, image, process-output, and runtime sizes are bounded. Pandoc normally runs with `--sandbox`. If a distribution build cannot load its external `reference.docx` or other DOCX data files under that flag, only the explicit `Could not find data file` diagnostic triggers a retry of the already-sanitized JSON syntax tree without the flag; raw Markdown is never passed to the fallback. DOCX packages are validated before LibreOffice is invoked with isolation and limits. These are application-level controls, not an operating-system sandbox, and this is not a general-purpose converter for arbitrary Markdown or DOCX.

- **Data profiles default to less exposure, and CSV output deliberately changes some text.** Profiles from `mrp inspect` and `mrp quality` withhold raw sample values by default and keep structure, types, missingness, cardinality, and numeric summaries. Only the explicit `--include-value-previews` option writes the first few non-null values per column into the profile and command output; those values may contain PII or other sensitive data, so use the option only for authorized, trusted material and protect the resulting artifacts accordingly. CSV exports prefix text that a spreadsheet could interpret as a formula with an ASCII apostrophe `'`; numeric values retain their original value and precision. The neutralized cleaned CSV is itself the registered downstream input, so affected text keeps that leading apostrophe when reloaded for analysis or reporting. The original parent remains raw and unchanged; this is not a byte-for-byte lossless round-trip.
- **Derived columns are not arbitrary code.** `derive` accepts only a restricted arithmetic, comparison, and boolean grammar over explicit column names, supported literals, and whitelisted operations; strings are limited to `==` and `!=` comparisons. Function calls, attribute access, indexing, chained comparisons, and other out-of-scope syntax are rejected with exit code 2 before evaluation. It is not a general expression-evaluation interface or a way around the supported method set.

## Install

Public artifacts are attached to [GitHub Releases](https://github.com/Karuisawa-Mrs/market-research-pipeline/releases/latest): wheel `market_research_pipeline-2.1.2-py3-none-any.whl`, source archive `market_research_pipeline-2.1.2.tar.gz`, skill bundle `market-research-pipeline-2.1.2.zip`, checksums, and an SBOM. Verify the downloaded files against the published checksums.

The recommended isolated CLI installation from the release wheel is:

```powershell
python -m venv .venv-mrp
.\.venv-mrp\Scripts\Activate.ps1        # Linux/macOS: source .venv-mrp/bin/activate
python -m pip install "<download-directory>/market_research_pipeline-2.1.2-py3-none-any.whl[layout]"
mrp --version
mrp doctor --format json
```

Or keep the CLI in its own `pipx` environment:

```powershell
pipx install "<download-directory>/market_research_pipeline-2.1.2-py3-none-any.whl"
pipx inject market-research-pipeline "PyMuPDF>=1.24"
```

**License note:** the optional `[layout]` extra installs PyMuPDF, which is dual-licensed under GNU AGPL-3.0 or an Artifex commercial license, not this project's Apache-2.0. The project does not bundle or redistribute PyMuPDF; installing it and complying with its terms are your choice. See [NOTICE](NOTICE). If that optional dependency's terms are unacceptable, do not install `[layout]` or inject PyMuPDF, and use only the draft/computation features that do not require it.

The official PyPI distribution name is `market-research-pipeline`; available versions are shown on the [PyPI project page](https://pypi.org/project/market-research-pipeline/). After publication, use `pipx install "market-research-pipeline[layout]"` or install it into an activated isolated venv. You can also install the verified release wheel directly, as shown above.

For host agents, download and extract the skill bundle `market-research-pipeline-2.1.2.zip`. It contains `SKILL.md`, `README.md`, `README.en.md`, `CHANGELOG.md`, `LICENSE`, `NOTICE`, `references/`, `scripts/mrp.py`, `src/mrp/`, and a `bundle-manifest.json`. It does **not** vendor third-party Python packages or system renderers. Codex and OpenCode are the documented target hosts; revalidation of those hosts on v2.1.2 is pending, and other hosts including DSH and Claude Code are unverified. See the [dependency and installation guide](docs/hosts/install-and-dependencies.md), [Codex guide](docs/hosts/codex.md), and [OpenCode guide](docs/hosts/opencode.md) for exact directories, environment setup, and limitations.

Contributors can install from a checkout with `python -m pip install -e ".[dev,layout]"`; see [CONTRIBUTING.md](CONTRIBUTING.md).

## Try the synthetic demo first

This creates a complete, finalized rehearsal project through the real engine. It uses fabricated inputs only, needs no project draft files, and lets you check that the installation and renderers work.

```powershell
mrp doctor --format json
mrp fixture --kind survey --dir runs/demo-survey
mrp validate --dir runs/demo-survey
```

The destination must be new or empty. With the full rendering toolchain available, open `runs/demo-survey/deliverables/report-simulated.docx` and the accompanying research-design, questionnaire, and sampling/fieldwork DOCX files. For a synthetic monthly forecasting rehearsal, run `mrp fixture --kind forecast --dir runs/demo-forecast`. Everything produced is synthetic and must not be cited as real-world evidence. See [examples/README.md](examples/README.md) for details.

## A real-data walkthrough

The complete Chinese [README](README.md) provides copyable JSON drafts for a short real-origin survey walkthrough using `--mode analyze`. Its workflow is:

1. Run `mrp doctor --dir <project>` and `mrp init --dir <project> --title "<title>" --mode analyze --profile professional`.
2. Draft a `purpose` decision describing the real decision use and scope. The user reviews and explicitly confirms it; only then run `mrp gate confirm ... --gate purpose`.
3. Draft and discuss the `design` decision. Confirm it only after explicit user approval.
4. Register an authorized, de-identified real survey file with `mrp inspect --origin real`. This flag is a source declaration, not proof of truthfulness, representativeness, or ethical compliance. The profile withholds raw sample values by default; only add `--include-value-previews` (also available on `mrp quality`) for trusted material when the authorized review genuinely requires seeing sample values, because the resulting artifacts may contain PII. Confirm the data decision and bind the input to the analysis track.
5. Submit an analysis plan. Submission validates it and registers it as `proposed`; it does not authorize execution. The copyable draft uses clearly inert `status: "draft"` and `confirmed_at: "PENDING-USER-CONFIRMATION"` placeholders because the schema requires a string. Only an explicit user decision followed by `mrp plan confirm` binds the confirmation record.
6. After user confirmation, run the confirmed plan with `mrp analyze`. Results remain subject to substantive review, report composition, layout checks, release confirmation, and finalization; later confirmations are never inferred from earlier ones.

The draft examples omit confirmation names and timestamps deliberately. A confirmation file must never pre-authorize a user's decision, and an agent must not run the confirmation command on the user's behalf before actual approval.

## What the runtime organizes

- Six decision gates: `purpose`, `design`, `data`, `method`, `inference`, and `release`. Changed decisions are appended with a replacement link rather than overwriting history.
- Six versioned plan types: questionnaire, sampling, simulation, quality, analysis, and forecast. Only confirmed, unmodified, non-stale plans bound to a valid decision may execute.
- Separate real and simulated tracks with input hashes, row markers, simulation audits, and derivation lineage.
- Risk-adjusted substantive review tied to artifact snapshots; changing a reviewed artifact invalidates the old review.
- Runtime-authored report facts and tables. Agents write interpretation plus restricted tokens; the runtime checks numeric provenance, disclosures, and sources. v2 emits figure-descriptor text blocks and does not generate embedded raster figures.
- Hash-bound DOCX layout reports and an atomic finalization gate that closes the manifest only with zero blockers.

## Documentation and community

| Topic | Entry point |
| --- | --- |
| Installation, dependencies, release assets, and host environment | [Installation and dependencies](docs/hosts/install-and-dependencies.md) |
| Target host guides | [Codex](docs/hosts/codex.md), [OpenCode](docs/hosts/opencode.md) |
| Agent protocol, CLI surface, and exit codes | [SKILL.md](SKILL.md) |
| Method references | [references/](references/) |
| Synthetic rehearsal examples | [examples/README.md](examples/README.md) |
| Release history | [CHANGELOG.md](CHANGELOG.md) |
| Contributing, support, and issue reports | [CONTRIBUTING.md](CONTRIBUTING.md), [SUPPORT.md](SUPPORT.md), [issue templates](.github/ISSUE_TEMPLATE/) |
| Governance and compatibility | [GOVERNANCE.md](GOVERNANCE.md) |
| Private vulnerability reporting and threat model | [SECURITY.md](SECURITY.md) |
| Code of conduct | [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md) |
| Citation metadata | [CITATION.cff](CITATION.cff) |

Development design drafts, provenance ledgers, refactoring reports, and delivery archives, where present, are not the current user protocol and create no additional functionality or compatibility promise. The current public contract is described by this README, [SKILL.md](SKILL.md), `references/`, the packaged schemas, and release notes.

Please report vulnerabilities privately as described in [SECURITY.md](SECURITY.md). Never post real survey responses, personal data, credentials, or unredacted logs in a public issue.
