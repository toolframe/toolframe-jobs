# Releasing toolframe-jobs

The distribution name is `toolframe-jobs`. The version is defined in `pyproject.toml`.
Release tags must exactly match `v<project.version>`. Ordinary CI never uploads
packages. The manual `publish.yml` workflow reruns validation and publishes only
artifacts produced by that successful run.

## Validate

Run from the repository with Python 3.14.7 and uv 0.12.8:

```sh
python3.14 scripts/validate_release.py --output build/release-dist
```

The output must be new or empty. Before dependencies are published, append
`--wheelhouse /path/to/matching-wheels`. The check builds wheel and sdist, checks
metadata and licenses, runs Ruff and package tests against an installed wheel,
and installs each distribution into a separate fresh consumer environment.
Optional database/service integrations require their documented fixtures.

Ubuntu runs the full package validation and supplies the release artifacts.
macOS installs the same wheel, starts its worker, reads the packaged usage guide
through `runtime.describe`, and checks that the worker exits when its input closes.
It also exercises async runner cancellation and workspace cleanup.
PRs and pushes to main run Ruff in `quality.yml`. Manual validation and
releases run Ruff in the package validation script. To run the macOS check locally,
pass the directory containing the wheel.

```sh
python3.14 scripts/validate_release.py --check-wheel build/release-dist
```

On PRs, pushes, and releases, Ubuntu resolves the candidate's Toolframe
dependencies from PyPI and records their versions and SHA-256 hashes.
macOS and the latest-SDK check use those verified files. The minimum-SDK check
resolves compatible dependencies at the declared SDK floor. Standalone weekly
checks resolve the latest compatible stable releases at run time.
For the local commands, the validator writes the selection alongside
`build/release-dist` in `build/release-dist-selection`. Pass `--selection PATH`
to both commands to share it from another location.

Publish any newly required SDK version before the plugin. Compatible Core or SDK
updates alone do not require a plugin release. The coordinated order and native CLI channels are documented in
[Toolframe's release guide](https://github.com/toolframe/toolframe-core/blob/main/docs/releasing.md).

## Trusted Publishers

Create a GitHub environment named `pypi`. On PyPI, configure a normal or
pending Trusted Publisher with these values:

| Field | Value |
| --- | --- |
| Project | `toolframe-jobs` |
| GitHub owner | `toolframe` |
| GitHub repository | `toolframe-jobs` |
| Workflow filename | `publish.yml` |
| Environment | `pypi` |

If publishing from another owner, use that actual owner in the publisher binding.
Follow [PyPI's Trusted Publishing guide](https://docs.pypi.org/trusted-publishers/using-a-publisher/).
Only the publishing job receives `id-token: write`; no PyPI API-token secret is
needed. Configure environment reviewers and release-tag protections as appropriate.

Jobs that fetch sibling repositories support the optional read-only
`TOOLFRAME_READ_TOKEN` GitHub secret. It must be able to read those repositories
while they are private. Public siblings require no extra token; secrets are not
available to untrusted fork PRs. `TOOLFRAME_REPOSITORY_OWNER` overrides the trusted
sibling owner where the workflow exposes that variable.

## Publish and verify

After the release commit and matching tag are available remotely, manually run
`publish.yml` at the matching `v<project.version>` tag to publish to PyPI.
A branch or mismatched tag is rejected. Downloaded files are the artifacts from
that run. The publishing job checks both filenames and their SHA-256 hashes
against the Ubuntu validation result. Published files cannot be replaced under
the same version.

After PyPI publication, verify a clean installation:

```sh
uv venv --python 3.14.7 build/consumer
uv pip install --python build/consumer/bin/python 'toolframe-jobs==0.2.1'
uv pip check --python build/consumer/bin/python
```

Test the specific artifact with dependencies from PyPI. Local artifact checks
alone do not demonstrate that the published package resolves correctly from
PyPI. Keep logs, hashes and exact revisions in CI artifacts or ignored local
evidence directories.
