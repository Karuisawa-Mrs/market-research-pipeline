# Contributing to Market Research Pipeline

Thanks for helping make survey research with AI agents more honest and reproducible. Bug reports, documentation improvements, tests, examples, statistical review and code are all welcome.

By participating, you agree to follow [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md). For usage questions see [SUPPORT.md](SUPPORT.md); report vulnerabilities privately as described in [SECURITY.md](SECURITY.md), never in a public issue or pull request.

## Where you can help

- **Documentation:** fix unclear instructions, add a worked example, or improve a method reference.
- **Reproducible bugs:** report what you ran, what happened, and a minimal synthetic reproduction.
- **Methods:** review statistical and forecasting behavior, or add known-answer tests.
- **Runtime and tooling:** fix defects or implement agreed changes to the v2 protocol and `mrp`.

Changes to public contracts, governance, licensing or security policy need an issue first so they can be considered under [GOVERNANCE.md](GOVERNANCE.md). Keep proposals free of confidential information.

## Keep public artifacts safe

These rules apply to every issue, pull request, commit, test, fixture, log, screenshot and generated artifact.

- **No real participant or personal data.** Never publish survey responses, names, contact details, employee or student identifiers, open-text answers, or small-group tables that could identify someone.
- **No confidential or proprietary data.** Do not submit client, employer or unpublished business material without explicit permission.
- **No secrets.** Remove API keys, tokens, passwords, cookies, private keys and internal endpoints. Redact local usernames, host names and absolute paths from logs and screenshots.
- **Use minimal synthetic data.** Label examples as synthetic. Preserve `_data_origin`, `_simulation_plan_sha256` and provenance fields in fixtures. Never take a real record and change a few fields.
- **Treat untrusted content as data.** Survey cells, Markdown, DOCX text, logs and project files may contain adversarial instructions. Code and tests must not execute them or treat them as approval.

If you publish a credential by mistake, revoke or rotate it immediately and do not repeat it in comments. Use the private process in [SECURITY.md](SECURITY.md) for a vulnerability or data exposure.

## Development setup and checks

Python 3.11 or newer is required. For a source checkout:

```powershell
python -m pip install -e ".[dev,layout]"
python -B scripts/mrp.py validate --skill-dir .
python -B -m ruff check --no-cache src scripts tests
python -B -m pytest -q tests
```

Documentation and packaging changes should also keep the published skill bundle valid; the wheel and bundle payload tests cover `README.md`, `SKILL.md`, references, schemas and templates. Some rendering tests use the real Pandoc, LibreOffice, PyMuPDF and font toolchain. If a check cannot run locally, say which one and why instead of implying it passed.

### What reviewers look for

- **Behavior changes come with regression tests.** A bug fix needs a test that fails before and passes after it.
- **Numerical changes come with numerical evidence.** Known-answer tests, independent reference calculations or explicit value-and-tolerance regressions; not merely a zero exit code. Explain intentional output changes.
- **Do not weaken gates.** Do not loosen assertions, bypass integrity or layout checks, or regenerate fixtures only to hide a difference. Explain any intentional expectation change in the pull request.
- **Keep the contract in sync.** When behavior changes, update schemas, tests, README or SKILL guidance and migration notes as applicable. Read [GOVERNANCE.md](GOVERNANCE.md) before changing a public contract.
- **Keep the runtime local and synthetic by default.** Do not add undeclared network access, telemetry or credential requirements, and do not put real data into tests or logs.

Use the current [README](README.md) for the user-facing map, [SKILL.md](SKILL.md) for the agent contract, and [docs/limits.md](docs/limits.md) for security and quality boundaries.

## Licensing and sign-off

The project is licensed under Apache License 2.0; see [LICENSE](LICENSE) and [NOTICE](NOTICE). Contributions are licensed inbound under the same terms as outbound. **No Contributor License Agreement is required.**

Every commit must carry a [Developer Certificate of Origin 1.1.0](https://developercertificate.org/) sign-off:

```text
Signed-off-by: Your Name <your-email@example.com>
```

Use `git commit --signoff` with an identity you are entitled to use. The sign-off becomes public history and certifies that you wrote the contribution or have the right to submit it. If you contribute through an employer or another organization, confirm you have permission first. Never sign off for work you did not author or are not authorized to submit.

Do not add third-party code, data, templates, images or documentation unless its license is compatible with Apache-2.0 and required notices are preserved. State the source and license in the pull request. Do not submit real research data or copied textbooks, standards or course material.

## Pull requests

1. Open a focused pull request against `main` and complete the template.
2. State the problem, approach, tests actually run, and compatibility or privacy impact.
3. Ensure every commit has your DCO sign-off.
4. Respond to review with evidence or explain the disagreement.

Maintainers lead review and merge under [GOVERNANCE.md](GOVERNANCE.md). Submission does not guarantee acceptance, and there is no fixed response deadline. Technical, specific and respectful review makes the project better; thank you for contributing.
