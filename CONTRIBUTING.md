# Contributing

Use English for repository content, code comments, documentation, issue titles, pull requests and release notes. Start from a clean checkout. Keep third-party code and private policies out of the tree unless provenance, redistribution rights, dependencies and redaction have been reviewed. Use invented examples, reserved domains and disposable accounts.

## Local development

Use Python 3.12, uv, Node 24 and npm. From the repository root run the following.

```sh
uv sync --locked
npm --prefix dashboard ci --ignore-scripts
npm --prefix dashboard run build
uv run adc serve
```

The dashboard is served from the same origin as the API. Rebuild it after an edit. Use a private temporary `ADC_HOME` for development. Keep personal and organization credentials separate. See [the configuration guide](docs/configuration.md) for local initialization.

## Focused checks

```sh
uv run ruff format adc tests examples
uv run ruff check adc tests examples
npm --prefix dashboard run format
npm --prefix dashboard run build
uv run pytest -q
git diff --check
```

Exercise the changed path using [independent acceptance](docs/acceptance.md). For new providers document authorization and revocation, operation-level scopes, data boundaries, evidence and known restrictions. Add a focused regression for a change to a permission, recovery path or state transition. Keep tests offline unless the operator explicitly opts into an authorized sandbox.

Schema upgrades use a new sequential file in `adc/migrations`. Update `SCHEMA_VERSION`, verify a prior database upgrades and document rollback. New protocol fields should be optional within v1. Keep platform behavior in [adapters](docs/adapters.md).

## Before publishing a release

- Review provenance, project licensing, [third-party terms](docs/dependencies.md), notices, lockfiles and generated artifacts. Include the static dashboard and migrations in the wheel. Inspect container users, mounted files and image contents.
- Scan the proposed tree and Git history with Gitleaks. Review changes even when scanners report no findings. Never use production data or an unsanitized incident report as a test fixture. Do not allowlist a real secret to make a scan pass.
- Audit dependencies, document the affected versions and resolve material issues. Reproduce the local installation and required recovery checks on each platform marked verified. Inspect the release archive independently from the checkout.
- Update [compatibility](docs/compatibility.md), [changelog](CHANGELOG.md) and known limitations. Clearly separate a provider contract check from a live result. Do not promote a capability based on a login or a screenshot.

Example commands for an operator with Gitleaks and secure registry access follow. Use an isolated directory containing only the intended source files for the tree scan. Keep any generated report private.

```sh
gitleaks git . --redact
gitleaks dir /path/to/reviewed-source --redact
uv export --frozen --no-dev --no-emit-project --no-hashes --no-annotate --no-header -o /tmp/adc-deps.txt
uvx pip-audit --disable-pip --no-deps -r /tmp/adc-deps.txt
npm --prefix dashboard audit
uv build --wheel
```

Report security concerns through the [private reporting procedure](SECURITY.md). Keep changes scoped to one outcome and include the commands used to verify it.
