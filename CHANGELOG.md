<!-- SPDX-License-Identifier: Apache-2.0 -->

# Changelog

[中文](CHANGELOG_CN.md) | English

## Unreleased

## v0.2.2 - 2026-12-03

- `py2rust` web-service parity fidelity (#73, #75): `record_parity_py.py` builds the asyncpg engine through `asyncpg_engine_uri`, which normalizes the scheme and maps `sslmode` query parameters to SQLAlchemy's `ssl` argument, and `ignore_headers` stays lowercase end to end; parity diff compares non-JSON bodies by raw bytes, tolerates the recorder's single-line comma-joined header baseline one-way (reverse joins still fail), and reports key-order and value differences separately, with golden-template and testclient-replay tests.

- `py2rust` web-service preflight and shell scripts (#76, #77): preflight collects wiring evidence only from top-level router functions found by brace matching with comments and literals masked, so impl blocks and test modules are no longer counted and the fallback full-file scan also masks comments while keeping the WARN; `parity.sh` exports `FSC_RS_ROOT` for the record/diff helpers, `verify-docker.sh` propagates real hook exit codes and injects bind addresses safely, and `lint_structure.sh` matches exemptions as whole lines.

- `.env` parsing and packaging safety (#72, #74): `parse_env_file` reads quoted values up to the matching closing quote with trailing comments stripped and cuts unquoted values at the first whitespace `#`; `scripts/package.py` stages each output file under a random exclusive name so concurrent or hijacked runs cannot clobber each other, with the `tooling_artifact` filtering covered by tests.

- Validation and prose checks (#78): fence detection uses CommonMark tokens so anchor checks only apply to prose (nested quotes, list items and tilde fences are handled), TAB checks skip fenced code, and exemption matching is exact-line; covered by new validator tests.

- `pr-review` protocol consistency (#79): the §9 pending-confirmation merge gate is cross-referenced from R18, §8 and §10 with R19's exceptions aligned, the diff fallback spells out the `http.https://github.com/.extraheader` credential key, chained-PR description handling is documented, CORS wording separates data sensitivity from credential mode, and the preflight placeholder conventions and the review-contracts API path are corrected.

- Docs dedupe and provenance (#80): experience entries move from `environment.md` into `review-contracts.md` and `ci-build.md` with index links updated, per-project applicability blocks across 24 files collapse into `applies_to` conditions, `docs/provenance.md` states `working_tree_sha256` is the input byte digest while `adapted_from_input` only marks adaptation (manifest booleans corrected) and the py2rust provenance pointer follows the authoritative field names; the v0.1.1 release note returns to its section and the CN changelog regains its `## 未发布` heading.

Released as `v0.2.2` from `main`; this does not imply real-task acceptance.

## v0.2.1 - 2026-12-02

- `pr-review` protocol and experience reconciliation (#64–#66): §01 preflight and §02 diff now share the same `baseRefOid` snapshot semantics, the probe-review advice and retired rule `R-PC42` are removed, the license gate points at `R17`, and the missing §12 first lines are added with stacked-PR wording unified across the protocol. In the experience library, `exp-152`'s 16 sub-entries become indexed `exp-160`–`exp-174`, with the one duplicating `exp-103` dropped, escape corruption (backslash paths, `replaceAll`) and an unbalanced backtick are repaired, machine paths and account names are parameterized, `exp-141`'s invalidation of `R-PC09`'s archive path is recorded, `exp-028` is aligned with `R03` and `exp-039`, and `exp-035`/`R-PC12` titles and index lines are corrected.

- `pr-review` placeholders and diff fallback (#65): gh-api-substitutable `{owner}/{repo}/{branch}` placeholders become `<OWNER>/<REPO>` with the convention documented, and the diff fallback (hooks, submodules, credential helper) is isolated with an explicit auth note.

- `py2rust` web-service profile hardening (#67–#69): parity comparison keeps duplicate response headers as lists, detects JSON key-order differences with a case opt-out, lowercases `ignore_headers`, compares non-JSON bodies by bytes and records multi-headers per line, with negative tests; `select_tests` uses `quotepath=off` and `-z` with untracked files and treats unclassifiable outside-crate changes as full runs; preflight counts wiring evidence only inside `router()` bodies and unifies case discovery; `parity.sh` falls back to the file name for missing case names and derives its paths from `FSC_RS_ROOT`; serve ports bind to `127.0.0.1`, `FSC_ENV_FILE` resolves to an absolute path, pre-build hook failures surface, `.env` parsing and postgres URI handling consolidate in `_config.py`, `lint_structure.sh` word splitting and `R9` markers are fixed, and the README environment table is synced. A follow-up fix restores the `_config` import split in `record_parity_py.py`: `parse_env_file` and `postgres_uri` had landed after the trailing inline comment and were undefined at runtime.

- Validation, packaging and CI (#63, #70–#71): `.workbuddy/` agent memory is untracked and ignored, and the validator reports any tracked hidden path outside repository infrastructure; `__pycache__` is exempt from the unreferenced scan, symlinked skill packages are rejected, anchors are scoped to prose using CommonMark fence tokens, archives are built in a staging directory before swap-in, and tests execute the real workflow scripts while cancelling only PR runs. Copy-out scripts and templates gain Apache-2.0 AND MIT SPDX headers, both READMEs document MIT, the manifest field is renamed to `adapted_from_input`, stale issue-harness references are replaced, `HOLD` semantics align with the `task-issue` contract, the v0.1.1 rename note is marked historical, the v0.1.0 changelog section is added and single-project assumptions are generalized. The Windows workflow test locates Git Bash explicitly instead of the System32 WSL stub, which exits with UTF-16 help text when no distribution is installed.

Released as `v0.2.1` from `main`; this does not imply real-task acceptance.

## v0.2.0 - 2026-12-02

- Add `pr-review` rules `R18` (confirm intent before rating) and `R19` (one complete review per round): an intent that stays ambiguous after the description, linked issues, tests and call sites goes back to the user instead of becoming a finding built on an assumption, and every finding of a round is published in that round rather than fed out across rounds. Both defer to the existing authorization, comment-channel and re-review rules. §0.6 now also states that a fix direction is written as a suggestion with its reason rather than a command, without changing the severity or replacing the §4 evidence requirement.

- Enrich `pr-review` from a second batch of six local reviewer agents: §5 item 4 grows a per-surface security admission checklist (server-side default-deny authorization, IDOR samples, SSRF, injection and upload paths, security configuration, session/password-reset/anti-automation, password storage), item 1 adds money-precision checks, §5.2 adds Python `eval`/`exec` and `yaml.safe_load` bans plus a TypeScript/frontend entry, §4 states grading follows consequences only and fix cost never lowers a grade, and the §10 report gains a structured pending-confirmation field for unresolved premises with their conditional grades. The six sources declare no license and serve as gap signals only; their static-analysis scripts are not imported — tool choice stays with the target repository per `R05`.

- Extend `pr-review` §5 item 2 with schema and data-migration checks: the destructive-DDL surface (dropped or renamed columns and tables, type narrowing, not-null backfills), whether rollout order permits a two-phase expansion with old and new code, whether the migration can roll back or is explicitly marked irreversible, and long-transaction, lock and timeout risk. The gap was signaled by a local expert package's data-migration reviewer; that source declares no license and was used as a signal only.

- Add `task-issue` template rows `A-11` (duplicate submission / uniqueness constraint, required when the task writes data or relies on a uniqueness constraint) and `A-12` (privilege-escalation samples, required when the task touches an authorization surface), and make the readiness checklist, planning and verification check them. The gap was identified by comparing a local expert's seven-category test-case design; that source declares no license and was used as a signal only.

Released as `v0.2.0` from `main`; this does not imply real-task acceptance.

## v0.1.4 - 2026-12-01

- Add an optional FastAPI / SQLAlchemy → axum / sqlx profile to `py2rust`: 500-boundary pre-fix gate, fixture-isolated golden, static preflight, offline parity, artifact diff and CI/CD toolchain. The profile defers to core evidence and gate rules, and does not expand write, deployment or review permissions.

Released as `v0.1.4` from `main`; this does not imply real-task acceptance.

## v0.1.3 - 2026-11-30

- Report a non-string frontmatter key as `unsupported frontmatter fields` instead of crashing and dropping every other finding (#16).
- Scan the repository once: the document loop, the reachability walk and the explicit-anchor check share a single read of every Markdown document (#17).
- Keep hidden files and directories out of distribution archives and out of the PASS count, report a document link into a hidden entry at validation time, and treat a hidden directory as a draft rather than a skill package (#18).
- Write `SHA256SUMS` with LF so `sha256sum -c` also passes off Windows, and fix the archive metadata so the same tree rebuilds into the same bytes (#19).
- Check whitespace over the whole pushed range; when the push has no trustworthy base, check every commit it contains (#20).
- Check the local gate with `git diff --check origin/main...HEAD` instead of the working tree (#21).
- Describe the current manifest fields and drop the references to a private workbench (#22).
- State the enforced `main-protection` ruleset in its own paragraph (#23).
- Record that private vulnerability reporting is enabled (#24).
- Store archive members instead of deflating them and order them by the case-sensitive POSIX path, so every CI matrix leg builds byte-identical archives, and compare their `SHA256SUMS` in a summary job (#25).
- Check a pull request on the result of merging it into its base instead of on its head alone (#26).
- Run the workflow for pushes to `main` only, so an update to a pull request runs the matrix once (#27).
- Mark three superseded facts in the apache-dubbo-go profile with the upstream commits that changed them, and record the serial Integration Test port collision as CI flakiness (#29).
- Report an entrypoint whose case differs from `SKILL.md` on every platform, instead of skipping its frontmatter checks or reporting a missing entrypoint (#30).
- Report a missing dependency of the archive builder by its own name instead of `No module named 'validate'` (#31).
- Resolve `LICENSE`, `NOTICE`, `agents/openai.yaml` and the `references`/`agents`/`assets` markers against directory entries, so a mis-cased distribution file is one defect with one message on every filesystem instead of passing locally and failing on Linux, and report a mis-cased repository `LICENSE` instead of silently skipping the license comparison there (#40).
- Report a mis-cased marker directory as `marker directory case differs` instead of dropping the finding on every platform, and report a directory link without an entry document once: the files inside it are accounted for by that finding instead of being reported as unreferenced too (#40).
- Require every skill package to be linked from `README.md` once that README announces any package, counting a link to any file inside the package — including a directory inside it that has no landing document — as an announcement, and exempt a mis-cased distribution file from the unreferenced report so its spelling is not also called an orphan (#40).
- Name the README cross-check on the `PASS` line only when it ran, so the line cannot read as evidence for a check the run skipped (#40).

Released as `v0.1.3` from `main`; this does not imply real-task acceptance.

## v0.1.2 - 2026-11-29

- Reject skill packages that ship files no Markdown link can reach; `LICENSE`, `NOTICE` and `agents/openai.yaml` stay exempt as the distribution files validation itself requires.
- Judge every link once, in one resolver shared by the reachability walk and the link check: a spelling that differs in case from the file on disk is reported as such on every platform, a directory link resolves to `index.md` or `SKILL.md` before anchors are checked, `..` is normalized before the disk is touched, a backslash separator is its own verdict, and a link that leads nowhere (missing file, dangling symlink) is reported missing rather than as an escape.
- Report an undecodable Markdown document, `LICENSE` or entrypoint as one error instead of a traceback that drops every remaining finding.
- Read and parse each document once: a full validation of this repository drops from 3.4s to 2.5s on Windows, and the suite grows from 22 to 36 cases.
- Add `pr-review` rule `R17` (dependency and license admission): classify newly introduced, promoted and version-changed dependencies, recheck the license when a package is promoted or upgraded, and treat an unexplained move to git, a local path, a fork or a look-alike name as a finding.

Released as `v0.1.2` from `main`; this does not imply real-task acceptance.

## v0.1.1 - 2026-11-27

- Add three standalone skills for Task Issue handoff, Python-to-Rust optimization and PR review.
- **Breaking:** rename the `task-issue-harness` skill to `task-issue`; remove the old installed directory and update `$task-issue-harness` invocations before upgrading.
- Rename the pull request review skill to `pr-review`.
- Rename the Python-to-Rust skill to `py2rust` and make its project settings repository-specific.
- Split workflow references; preserve review rule IDs and index 10 repository profiles and historical diagnoses.
- Retire conflicting historical thread instructions and record source hashes and working-tree revisions.
- Add offline validation, regression tests and Linux/Windows CI configuration.
- Complete bilingual community documentation, unofficial Chinese license translation and package notices.

Released as `v0.1.1` from `main`; this does not imply real-task acceptance.

## v0.1.0 - 2026-11-27

- Import the maintainer-provided requirement / task-handoff, Python-to-Rust migration and pull-request review workflows as the first three skills (`task-issue-harness`, `py2rust`, `pr-review`) with bilingual project documentation (#1).
- Add assertion audits, verification loops and record-once replay to `py2rust` (#2).
- Align the implementation replay step with the baseline capture rule (#3).

Released as the `v0.1.0` tag from `main`; this does not imply real-task acceptance.
