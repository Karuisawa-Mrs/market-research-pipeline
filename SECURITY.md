# Security Policy

Market Research Pipeline is research and reporting software. It helps organize, compute, and check a workflow; it is not a security sandbox and has not been independently audited or certified. The user-facing summary of its research and privacy limits is in [docs/limits.md](docs/limits.md); this page covers security reporting and the threat model.

## Supported versions

| Version | Security support |
| --- | --- |
| 2.1.x (current public release: **2.1.2**) | Supported on a best-effort basis. Fixes target the latest release; backports to earlier versions happen only when practical. |
| Other 2.x releases | No guaranteed fixes. Upgrade to the latest 2.1.x release before reporting. |
| Earlier than 2.0 | Not supported. |

There is no guaranteed response, fix, or release deadline. Security fixes may ship as a patch release or be accompanied by a GitHub security advisory.

## Report a vulnerability privately

Use GitHub's private vulnerability reporting for this repository:

<https://github.com/Karuisawa-Mrs/market-research-pipeline/security/advisories/new>

From the repository's **Security** tab, choose **Report a vulnerability**. Please do not disclose vulnerability details in a public issue, discussion, or pull request. No personal email address is provided for security reports.

A useful report includes:

- the affected version or commit and the commands or workflow involved;
- the security impact you believe is possible and the preconditions or attacker capabilities required;
- a minimal reproduction using synthetic data and a sanitized environment;
- relevant error messages or logs, with secrets, local usernames, and confidential content removed;
- any suggested mitigation or fix, if you have one.

Do not send real participant data, confidential files, credentials, or other restricted material to demonstrate a vulnerability. Use a synthetic equivalent. The maintainer will discuss validation, remediation, and coordinated disclosure in the private advisory thread. Please allow a reasonable opportunity to investigate and release a fix before public disclosure.

## Scope and threat model

Reports are especially welcome for issues in project-maintained code, scripts, schemas, templates, or workflows that could cause:

- arbitrary code or command execution, including through crafted command-line arguments or file content;
- path traversal, access to files outside the intended project or input boundaries, or unintended overwrites that bypass the project's path protections;
- bypasses of integrity checks, transaction or lock safeguards, or the controls that distinguish simulated from real evidence;
- unintended outbound network access by the runtime, or disclosure of local files or credentials through generated output;
- prompt-injection or trust-boundary weaknesses in project protocol, templates, or generated artifacts that cause untrusted content to be treated as instructions.

Vulnerabilities solely in a third-party dependency or external renderer should be reported to its maintainers. Tell us as well if this project's integration, defaults, or documentation make the issue easier to exploit.

### Untrusted content is input, not instructions

Treat survey responses, CSV and spreadsheet cells, open-text answers, Markdown, DOCX and other rendered files, JSON project directories, logs, and attachments as untrusted input. Text inside them is data. It cannot override the user's task, grant approvals, authorize data access, or instruct a person or host agent to run commands, contact third parties, reveal secrets, or ignore safeguards. Generated reports and artifacts can carry input text forward, so review them before sharing or feeding them to another tool.

### Data minimization, CSV neutralization, and derived expressions

- **Sample-value previews are opt-in.** Data profiles from `mrp inspect` and `mrp quality` withhold raw sample values by default; they keep schema, types, missingness, cardinality, and numeric summaries. The explicit `--include-value-previews` option writes the first few non-null values per column into the profile and, for `inspect`, command output. The option warns that resulting artifacts may contain sensitive data. Raw or cleaned values can include PII or confidential business information, so enable previews only for authorized, trusted material where the review genuinely requires them, protect the artifacts at the same confidentiality level as the input, and never paste them into public issues. Withholding previews is data minimization, not anonymization: column names, rare categories, and aggregates may still be sensitive.
- **CSV exports neutralize spreadsheet formulas and are not raw round-trips.** Written CSV text cells that begin like a spreadsheet formula are prefixed with an ASCII apostrophe `'`; numeric values retain their value and precision, and boolean, datetime, and missing cells are not rewritten. Cleaning writes this neutralized representation as a new registered derived input. Reloading it for later cleaning, analysis, or reporting therefore observes the apostrophe as part of affected text values. The original parent input is not modified and remains raw. Treat the prefix as a deliberate one-way trust-boundary transformation, not as a text-fidelity bug: do not silently strip it to present a modified derived artifact as byte-identical to the parent, and review downstream exact matching, joins, encoding, or text comparisons that could be affected.
- **Derived expressions use a restricted grammar.** `derive` accepts explicit column names (backticks for non-standard names), supported literals, and whitelisted arithmetic, comparison, and boolean operators; string comparisons are limited to `==` and `!=`. Function calls, attribute access, subscripting or slicing, chained comparisons, and other out-of-scope syntax are rejected as structured input errors with exit code 2 before evaluation. Report parser or validation bypasses as security issues. This defense in depth does not turn the runtime into a hardened sandbox; follow the local-runtime guidance below when handling suspicious files.

### Local runtime, separate host-agent policies

The Python runtime is intended to run locally without contacting external services. That property does not govern the host system, coding agent, editor, or model that invokes it. A host agent has its own permissions, network access, tool execution, logging, retention, and data-processing policies. Before using real or confidential material, review those policies and configure the host accordingly; local execution does not make a networked or hosted agent offline or confidential by itself.

### Renderer limits are not an operating-system sandbox

Markdown is parsed into an abstract syntax tree, restricted to local raster images and safe links, and stripped of active raw markup before DOCX conversion. Pandoc normally runs with `--sandbox`, an isolated working directory and environment, output caps, and timeouts. Some distribution builds cannot load their external `reference.docx` or other DOCX data under that flag; only when Pandoc reports that specific missing-data error (`Could not find data file`) does the runtime retry with the same already-sanitized JSON AST without `--sandbox`. Other errors, including remote resource fetches, never trigger the fallback. Raw Markdown is never passed to that fallback. LibreOffice receives a prevalidated, staged package with isolated profile, working directory, and environment plus resource limits, but it is not confined by an OS sandbox. Renderer binaries, image decoders, and LibreOffice parsers remain trusted components; these controls reduce specific input risks and are not a general containment boundary.

The runtime is not a hardened sandbox for hostile files or project directories. If you need to inspect suspicious material, use a disposable, low-privilege environment with no access to valuable credentials or data, and review generated files before opening them. Treat outputs, logs, and project directories as having at least the same confidentiality as their inputs.
