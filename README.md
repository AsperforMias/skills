<!-- SPDX-License-Identifier: Apache-2.0 -->

# Dubbogo Skills

[中文](README_CN.md) | English

Agent skills for requirement analysis, task handoff, Python-to-Rust optimization and pull request review. The skills provide focused entrypoints with references loaded by role, stage and risk.

This is a community repository under the Dubbogo GitHub organization. It does not claim ASF project status or endorsement. Apache-2.0 is the license, not a project-status designation.

## Skills

| Skill | Use when | Deliverable |
|---|---|---|
| [task-issue](task-issue/SKILL.md) | Clarifying requirements, preparing Task Issues, or implementing approved contracts | Reviewable contracts and evidence-bound handoffs |
| [py2rust](py2rust/SKILL.md) | Analyzing or executing Python-to-Rust optimization units in any Python repository | Semantic, native-path, installed-wheel and performance evidence |
| [pr-review](pr-review/SKILL.md) | Reviewing PRs, updated Heads and merge readiness | Current-snapshot findings and authorized inline comments |

The review package indexes 10 repository profiles and historical diagnostic material. Fork identities remain separate. Diagnostic experience does not automatically add mandatory checks.

When `REVIEW_ROOT` is unset, PR review mirrors use `~/pr-review` by default (Windows: `%USERPROFILE%\pr-review`). Set it to use another task-specific location.

## Installation

Clone this repository, then copy the **whole directory** of a selected skill into your runtime's supported discovery directory. For example, run from the clone root:

```powershell
$skillName = 'task-issue'
$skillRoot = Join-Path $env:USERPROFILE '.agents\skills'
$destination = Join-Path $skillRoot $skillName
if (Test-Path -LiteralPath $destination) { throw "Already installed: $destination" }
New-Item -ItemType Directory -Force -Path $skillRoot | Out-Null
Copy-Item -LiteralPath (Join-Path (Get-Location) $skillName) -Destination $destination -Recurse
```

```sh
skill_name=task-issue
skill_root="$HOME/.agents/skills"
mkdir -p "$skill_root"
if [ -e "$skill_root/$skill_name" ]; then
  echo "Already installed: $skill_root/$skill_name" >&2
  exit 1
fi
cp -R "./$skill_name" "$skill_root/$skill_name"
```

**Historical note (v0.1.1):** that release renamed the skill directory from `task-issue-harness` to `task-issue`. Installations made after v0.1.1 are unaffected; for an older layout, remove the old `task-issue-harness` directory from your skill root before installing `task-issue`, otherwise both packages are discovered, the stale copy keeps resolving, and `$task-issue-harness` invocations do not migrate. Update existing invocations to `$task-issue`. Remove the old `task-issue-harness` directory from your skill root before installing `task-issue`; otherwise both packages are discovered, the stale copy keeps resolving, and `$task-issue-harness` invocations do not migrate. Update existing invocations to `$task-issue`.

These examples refuse to replace an existing installation. Use your runtime's configured path if different. Refresh or reopen the agent session as required, and confirm the skill is listed before relying on automatic selection. Every package includes `LICENSE` and `NOTICE` and works without sibling skills, the original working directory or a mandatory MCP server. Installation is manual; no global agent configuration is modified.

## Usage

```text
Use $task-issue to prepare Task Issue drafts only for this requirement.
Use $task-issue to implement the approved Issue using its existing authorization.
Use $py2rust to assess a first Python-to-Rust unit; do not implement yet.
Use $pr-review to review this PR locally without posting comments.
```

Automatic discovery does not grant permission to publish, push, merge or deploy. Preserve current user instructions and valid prior authorization. Select one review protocol rather than stacking conflicting legacy review skills. The harness retains explicit contract approval and execution-mode gates.

## Structure and maintenance

Each skill has `SKILL.md`, `agents/openai.yaml`, and references. Task Issue output templates live in `assets/`. The repository also includes `scripts/validate.py`, validator regression tests, `.github/` collaboration templates and CI, and `docs/` conversion evidence.

Read [architecture](docs/architecture.md), [provenance](docs/provenance.md), [source manifest](docs/source-manifest.json), and [behavioral validation](docs/validation.md). This repository is the maintained source for these packages; upstream documents are not loaded at runtime or synchronized automatically. The import manifest records each source's working-tree SHA-256 and whether it differs from the imported input. An import date does not refresh a historical validation date. Community documents are bilingual; skill instructions and references currently use Chinese.

## Validation

Python 3.11+ is required only to validate the repository, not to use the skills. From the clone root:

```sh
python -m venv .venv
# Activate .venv using your shell, then:
python -m pip install -r requirements-dev.txt
python -m pip check
python -m ruff check scripts tests
python -m ruff format --check scripts tests
python -m ruff check --isolated --select E9,F py2rust/scripts py2rust/assets
python scripts/validate.py
python -m unittest discover -s tests -v
python -m scripts.package --output-dir dist
git diff --check origin/main...HEAD                           # committed work
git diff --cached --check                                     # staged
git diff --check                                              # unstaged
```

On Windows without activation, use `.venv\Scripts\python.exe` for subsequent Python commands. Checks cover package metadata, distribution and UI files as spelled on disk, fences, Markdown links, unreferenced files, machine-path rejection, explicit rule/experience index anchors, and the README package list. The package command builds and independently validates one zip per skill and writes `SHA256SUMS`. Checks do not execute workflows, verify remote URLs or prove agent behavior. CI runs the same gates on Linux and Windows with Python 3.11 and 3.14, uploads the validated packages, and checks the exact PR or pushed diff for whitespace errors. Changes reach `main` only through a pull request that passes all four `validate` checks and the `Archives are byte-identical across the matrix` summary check, and the `main-protection` ruleset blocks deletion and non-fast-forward pushes there; repository administrators keep the bypass role for releases and incidents. See [offline scenarios](docs/validation.md) for behavioral changes.

## Community and license

See [Contributing](CONTRIBUTING.md), [Code of Conduct](CODE_OF_CONDUCT.md), [Security](SECURITY.md), [Support](SUPPORT.md) and [Changelog](CHANGELOG.md), each with a Chinese version.

Licensed under [Apache-2.0](LICENSE). [LICENSE_CN.md](LICENSE_CN.md) is an unofficial reading translation; the unmodified English license governs. Preserve [NOTICE](NOTICE) and [attribution](docs/provenance.md) when redistributing. Names and trademarks remain with their owners. The `py2rust` web-service profile additionally carries `Apache-2.0 AND MIT` code (see [NOTICE](NOTICE) and `py2rust/licenses/`); its copy-out scripts and templates carry an `SPDX-License-Identifier: Apache-2.0 AND MIT` header.
