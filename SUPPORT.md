# Getting help

Market Research Pipeline is a volunteer-maintained community project. Support is best-effort; there is no paid tier or guaranteed response time.

## Start here

- **Install or run problems:** read the [installation guide](docs/hosts/install-and-dependencies.md), run `mrp doctor --format json`, and keep its report if safe to share. `draft_ready` covers computation and drafting; `release_ready` also requires the rendering and layout tools.
- **How something works:** the [README](README.md) maps the workflow. For a copyable real-data example see the [walkthrough](docs/walkthrough.md); for protocol details see [SKILL.md](SKILL.md).
- **Question about methods or limits:** check the relevant [reference guide](references/) and [scope, quality and security boundaries](docs/limits.md).
- **Bugs and feature requests:** search existing issues, then use the [issue forms](.github/ISSUE_TEMPLATE/). Complete the environment and reproduction fields.
- **Security vulnerabilities:** do not open a public issue. Follow private reporting in [SECURITY.md](SECURITY.md).
- **Conduct concerns:** follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). Never publish a report or another person's details in an issue.

An incomplete report may be redirected to the missing information. A response or accepted issue is not a promise to implement a change by a particular date.

## What makes a report reproducible

Include the smallest information that explains the problem:

- `mrp --version` output, the commit or release you tested, and how it was installed (source checkout, wheel or unpacked skill bundle).
- Python version and operating system. Include Pandoc, LibreOffice or PyMuPDF versions when rendering or layout is involved.
- The exact command or agent step, expected behavior, actual behavior, and the full `error.code`, `error.reason`, `fix` and exit code when available.
- A minimal reproduction built from synthetic data. `mrp fixture --kind survey --dir <new-empty-dir>` or `--kind forecast` is preferable to sending a private project.

Remove secrets, usernames, host names, absolute paths and anything confidential before attaching logs or screenshots. **Never upload real survey responses, contact details, employee or student records, client data, API keys, tokens, cookies or private keys.** If an attachment cannot be shared safely, describe a synthetic equivalent. The contribution rules in [CONTRIBUTING.md](CONTRIBUTING.md) apply to every public report.
