# Governance

Market Research Pipeline is a lightweight, maintainer-led open-source project. This document records who is responsible for it, how decisions are made, and which compatibility promises accompany releases. It describes how the project operates on the public 2.x line, currently released as **2.1.2**, and is updated as the project grows.

## Maintainer and contributors

**Current maintainer:** [@Karuisawa-Mrs](https://github.com/Karuisawa-Mrs) is the sole listed maintainer for the v2.1.2 public release and is the code owner in [.github/CODEOWNERS](.github/CODEOWNERS).

The maintainer is responsible for the repository, releases, security coordination, licensing and attribution notices, community conduct, and final decisions on contributions. Maintainer rights include merging, declining, or reverting changes, cutting releases, and updating protected settings and release channels.

**Contributors** are anyone who reports an issue, improves documentation or tests, submits code or fixtures, or reviews a change. Contributions are welcome under [CONTRIBUTING.md](CONTRIBUTING.md), but contributing or commenting does not grant merge rights or ownership of project decisions.

The maintainer may add another maintainer, delegate a specific responsibility, or record a departure by updating this document and `.github/CODEOWNERS`. Additional maintainers are listed only after they accept the responsibility; this file does not imply that unnamed reviewers or organizations have authority over the project.

## Decision making: maintainer-led lazy consensus

Decisions happen in public issues and pull requests whenever possible so that reasoning and tradeoffs remain visible. The model is **lazy consensus led by the maintainer**, not majoritarian voting.

- **Routine changes** such as typo fixes, documentation clarifications, small bug fixes with tests, or uncontroversial maintenance are accepted once the maintainer has had a reasonable opportunity to review and no maintainer has requested changes or raised a blocking objection. Silence from the wider community is not a vote, and no minimum number of community approvals is required.
- **Significant changes** require explicit maintainer approval. These include changes to the CLI, JSON output, schemas or versioning; changes to the runtime's trust, privacy, file-handling, or simulation safeguards; new dependencies or bundled assets; and changes to licensing, governance, security, or conduct policy. The proposal should explain the need, alternatives, compatibility impact, tests, and licensing implications. The maintainer will state the decision and the reason for any rejection or requested redesign.
- **Objections** should be specific, actionable, and about the proposal rather than the person. A maintainer's unresolved objection blocks acceptance until it is addressed or the maintainer explicitly overrules it with a recorded rationale. The maintainer is the final decision-maker when consensus is not reached.
- **Urgent matters** may be handled with less prior notice. Security vulnerabilities are triaged privately under [SECURITY.md](SECURITY.md); a fix or release may be prepared before public discussion. The maintainer should disclose the change and rationale once disclosure is safe. Code of conduct reports are governed by [CODE_OF_CONDUCT.md](CODE_OF_CONDUCT.md).

The maintainer sets any review window appropriate to the change. No fixed SLA applies to review, response, or release decisions.

## Releases and compatibility

Project releases follow **Semantic Versioning** (`MAJOR.MINOR.PATCH`) for the published software. The package version and runtime version for a release must agree.

The public contracts covered by this policy include:

- CLI commands, options, exit-status meanings, and documented behavior.
- Machine-readable JSON outputs and their documented fields and semantics.
- Published v2 JSON Schemas and persisted v2 project state. The contract version (`schema_version`) is distinct from the package release number.

Within major version 2, the project aims to avoid silent breaking changes to these contracts. Compatible additions may ship in a minor release; backward-compatible bug fixes ship in a patch release. Removing or renaming public fields or commands, changing their type or meaning incompatibly, rejecting v2 data that was valid before, or requiring a breaking migration generally requires a new major release. A schema-incompatible change requires a new schema version and a documented migration path, not a silent edit to the meaning of v2.

The maintainer decides whether a change is breaking and records the reasoning in the pull request. Every compatibility-affecting change needs tests and suitable documentation. Deprecations should be documented with their replacement before removal where feasible, but this project makes no fixed promise about how long a deprecated interface will remain.

## Changes to this document and limits of support

Changes to governance use the significant-change process above and are merged only by the maintainer. The project is maintained on a best-effort basis by volunteers; it does not promise paid support, a fixed release cadence, or response or repair deadlines. Security support is described in [SECURITY.md](SECURITY.md), and community support channels in [SUPPORT.md](SUPPORT.md).
