# Support

Market Research Pipeline is maintained as a community project. Support is provided on a best-effort, volunteer basis. There is no paid support tier and no fixed SLA for responses, review, or fixes.

## Where to get help

- **Usage and installation questions:** first read [README.md](README.md), [SKILL.md](SKILL.md), the relevant [reference guide](references/), and the limitations documented there. Run `mrp doctor` and include its report if it is safe to share.
- **Bug reports and feature requests:** search existing issues, then use the repository's [issue forms](.github/ISSUE_TEMPLATE/). Choose the form that matches your report and complete its environment and reproduction fields.
- **Security vulnerabilities:** do not open a public issue. Follow the private reporting instructions in [SECURITY.md](SECURITY.md).
- **Code of conduct concerns:** see [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). That document states whether a private, monitored reporting channel is active; never publish a conduct report or another person's details in an issue.

Maintainer time is limited. An incomplete report may be closed or redirected to the requested information. A support response or accepted issue is not a promise to implement a particular change or deliver it by a particular date.

## What to include in a request

Provide the minimum information needed to understand and reproduce the problem:

- The exact `mrp --version` output or the commit you tested, and the release or installation channel (editable source checkout, built wheel, or unpacked skill bundle).
- Python version and operating system/version. Mention relevant Pandoc, LibreOffice, or PyMuPDF versions only when rendering or layout is involved.
- The command or workflow step, expected behavior, actual behavior, and a minimal reproduction using synthetic data. Include the full error code and message when available.
- Logs or screenshots only after removing secrets, local usernames, host names, absolute paths, and anything confidential.

Use a tiny synthetic project or example rather than a complete private project directory. If an attachment cannot be shared safely, describe a synthetic equivalent; do not upload raw survey files, contact details, employee or student records, client data, API keys, tokens, passwords, cookies, or private keys. See [CONTRIBUTING.md](CONTRIBUTING.md) for the data rules that apply to every public contribution.
