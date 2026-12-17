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
uv run ruff format adc tests examples scripts
uv run ruff check adc tests examples scripts
npm --prefix dashboard run format
npm --prefix dashboard run build
uv run pytest -q
git diff --check
```

Exercise the changed path using [independent acceptance](docs/acceptance.md). For new providers document authorization and revocation, operation-level scopes, data boundaries, evidence and known restrictions. Add a focused regression for a change to a permission, recovery path or state transition. Keep tests offline unless the operator explicitly opts into an authorized sandbox.

Schema upgrades use a new sequential file in `adc/migrations`. Update `SCHEMA_VERSION`, verify a prior database upgrades and document rollback. New protocol fields should be optional within v1. Keep platform behavior in [adapters](docs/adapters.md).

## Check the Linear schema

The [offline collaboration tests](tests/test_reply_checks.py) use HTTP fixtures and temporary signing keys. To validate all fixed GraphQL documents against the [upstream SDK schema](https://github.com/linear/linear/blob/b797096f0d5a3a53c88e6203da9b657542e9d776/packages/sdk/src/schema.graphql) used for this release, save it outside the checkout and run the following. The schema and optional development tool stay outside the application distribution.

```sh
printf '%s  %s\n' 4dc7750383f906a7b772af021101c6a43b8976204b2c508361388f83441e0694 ../schema.graphql | sha256sum -c -
uv run --no-project --python 3.12 --with graphql-core==3.2.14 python scripts/check_linear.py ../schema.graphql
```

A schema check covers operation names, argument types and selected fields. Validate real grants, IDs, rate limits, webhook behavior and activity timing separately.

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
```

## Build and test a release

Run these commands in a trusted checkout with Git, Python 3.12, uv 0.13.9, Node 24, npm 11 and Gitleaks 8.30. Use a new output directory and a new virtual environment.

```sh
python3 scripts/release.py --repeat --out dist/release
(cd dist/release && sha256sum -c SHA256SUMS)
uv venv --python 3.12 dist/check
uv pip sync --python dist/check/bin/python --require-hashes dist/release/runtime-*.txt
uv pip install --python dist/check/bin/python --no-index --no-deps dist/release/*.whl
uv pip check --python dist/check/bin/python
dist/check/bin/python scripts/smoke.py
dist/check/bin/python scripts/check_gemini.py
```

The builder exports only the Git tree at HEAD. Pass `--staged` to test the proposed index before committing. Verify that the displayed tree ID matches `git rev-parse 'HEAD^{tree}'` before publication. The builder scans the exported tree and unpacked wheel, checks the wheel manifest, migrations, local assets and third-party notices, and emits a source archive, wheel, hashed requirements, runtime inventory and SHA-256 manifest. With `--repeat` the two builds use separate working directories and must produce identical bytes. Record tool versions because a different compiler, platform or archive library can change the bytes. A checksum alone does not authenticate the publisher.

The smoke test starts the installed binary on a temporary loopback port with a new private home. It claims the prepared project, approves synthetic work, verifies session continuation and restores a checked snapshot in a fenced directory. It uses no external account.

To include the optional export path, install `age` and `age-keygen` on the test host and pass `--age` to the installed Python invocation of `scripts/smoke.py`. The test generates a temporary identity, encrypts only the test snapshot, decrypts it and checks the original digest before rehearsing recovery. Never use a production identity in the test.

Report security concerns through the [private reporting procedure](SECURITY.md). Keep changes scoped to one outcome and include the commands used to verify it.
