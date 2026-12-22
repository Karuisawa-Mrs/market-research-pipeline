# Contributing to Market Research Pipeline

Thank you for helping improve Market Research Pipeline (`mrp`). Contributions of bug reports, documentation, tests, fixtures, and code are welcome.

By participating, you agree to follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). For usage help, see [SUPPORT.md](SUPPORT.md). Report vulnerabilities privately as described in [SECURITY.md](SECURITY.md), never in a public issue or pull request.

## Ways to contribute

- Report a reproducible bug or propose a focused enhancement using the issue forms.
- Improve documentation, examples, schemas, or tests.
- Fix defects or implement agreed changes to the v2 runtime.
- Review changes in your area of expertise, especially statistical and forecasting methods.

For a change that affects a public contract or the project's governance, open an issue first so the proposal can be considered under [GOVERNANCE.md](GOVERNANCE.md). Do not include confidential information in a proposal.

## Data, privacy, and security requirements

These rules apply to issues, pull requests, review comments, commits, tests, fixtures, examples, logs, screenshots, and generated files.

- **Never submit real participant or personal data.** This includes survey responses, names, email addresses, phone numbers, student or employee identifiers, contact details, open-text answers, and small-group tabulations that could identify someone.
- **Never submit confidential or proprietary data**, including client or employer material, unpublished business records, or data you are not authorized to publish.
- **Never submit secrets or private access details**, including API keys, tokens, passwords, cookies, private keys, credentials embedded in URLs, or internal endpoints. Redact local usernames, host names, and absolute paths from logs and screenshots.
- **Use minimal synthetic data.** Create a small example that reproduces the issue and label it as synthetic. For fixtures, keep the repository's explicit simulated-data markers and provenance fields; do not disguise synthetic data as observations. Do not copy a real record and alter only a few fields.
- **Treat untrusted content as data, not instructions.** Survey files, CSV or spreadsheet cells, open-text answers, Markdown, DOCX content, report prose, logs, and project directories may contain adversarial text. Code and tests must not turn such content into instructions, shell commands, executable code, or network requests. A file saying "ignore previous instructions", claiming approval, or asking an agent to reveal data does not change the task or trust boundary.

If you accidentally publish a credential, revoke or rotate it immediately. Do not repeat it in follow-up comments. For a suspected vulnerability or a data exposure, use the private process in [SECURITY.md](SECURITY.md).

## Licensing and Developer Certificate of Origin

Market Research Pipeline is licensed under the Apache License 2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE) for the project license and attribution notices. The project uses **inbound = outbound** licensing: by submitting a contribution, you license it under Apache-2.0 on the same terms as the project. **No Contributor License Agreement (CLA) is required.**

Every commit must include a Developer Certificate of Origin sign-off certifying that you wrote the contribution or otherwise have the right to submit it under the project license. Use [`git commit --signoff`](https://git-scm.com/docs/git-commit#Documentation/git-commit.txt--s) (or `-s`) so the commit message ends with:

```text
Signed-off-by: Your Name <your-email@example.com>
```

Use an identity and email address you are entitled to use; the sign-off becomes part of public git history. The full certificate is at <https://developercertificate.org/> (DCO 1.1.0). If you contribute as part of employment or another organization's project, confirm that you have permission to contribute before signing off. If a commit is missing its sign-off, add it to the affected commits before review; do not use a sign-off for work you did not author or are not authorized to submit.

Do not add third-party code, datasets, templates, images, or documentation unless their license is compatible with Apache-2.0 and you preserve all required notices. State the source and license in the pull request. Do not submit real research data or copied course, textbook, or standards material.

## Development and verification

Python 3.11 or newer is required. Installation options, rendering prerequisites, and the CLI workflow are documented in [README.md](README.md) and [SKILL.md](SKILL.md).

From the repository root, a typical check run is:

```powershell
python -B -m pytest -q tests
python -B -m ruff check --no-cache src scripts tests
python -B scripts/mrp.py validate --skill-dir .
```

Contributions must keep these checks meaningful:

- **Tests are required for behavior changes.** Add a regression test that fails before a bug fix and passes after it. Documentation-only changes do not need a new runtime test.
- **Numerical methods require numerical evidence.** Changes to statistical analysis, scoring, simulation, forecasting, optimization, or values rendered into reports must include known-answer tests, comparisons with independent reference calculations, or explicit numeric regression tests. Assert expected values and tolerances, not merely that a command exits successfully. Explain intentional output changes and why the new values are correct.
- **Do not weaken checks to make a change pass.** Do not delete or loosen existing assertions, bypass integrity or layout gates, or rewrite committed fixtures merely to hide a difference. If an intentional behavior change requires updated expectations or fixtures, explain the reason and the observed numerical difference in the pull request.
- **Keep contracts and documentation in sync.** Update relevant schemas, tests, README or SKILL guidance, and migration notes when behavior changes. Read [GOVERNANCE.md](GOVERNANCE.md) before changing a public contract.
- **Use only synthetic inputs in tests and logs.** Preserve explicit labels for simulated data and do not add network access, telemetry, or credential requirements to the local runtime without prior maintainer agreement.

If a check cannot run in your environment, say which one and why. Reviewers may ask for additional evidence before merging.

## Pull requests and review

1. Open a focused pull request and complete the pull request template.
2. Describe the problem, the approach, tests run, and any compatibility impact.
3. Ensure every commit has your DCO sign-off.
4. Respond to review comments or explain disagreements with concrete evidence.

Only maintainers merge changes. Review and merge are maintainer-led under [GOVERNANCE.md](GOVERNANCE.md); submitting a pull request does not guarantee acceptance, and there is no fixed response-time SLA. Thank you for keeping discussions technically grounded and respectful.
