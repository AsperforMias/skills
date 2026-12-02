<!-- SPDX-License-Identifier: Apache-2.0 -->

# Changelog

[中文](CHANGELOG_CN.md) | English

## Unreleased

## v0.2.0 - 2026-12-02

- Add `pr-review` rules `R18` (confirm intent before rating) and `R19` (one complete review per round): an intent that stays ambiguous after the description, linked issues, tests and call sites goes back to the user instead of becoming a finding built on an assumption, and every finding of a round is published in that round rather than fed out across rounds. Both defer to the existing authorization, comment-channel and re-review rules. §0.6 now also states that a fix direction is written as a suggestion with its reason rather than a command, without changing the severity or replacing the §4 evidence requirement.

- Enrich `pr-review` from a second batch of six local reviewer agents: §5 item 4 grows a per-surface security admission checklist (server-side default-deny authorization, IDOR samples, SSRF, injection and upload paths, security configuration, session/password-reset/anti-automation, password storage), item 1 adds money-precision checks, §5.2 adds Python `eval`/`exec` and `yaml.safe_load` bans plus a TypeScript/frontend entry, §4 states grading follows consequences only and fix cost never lowers a grade, and the §10 report gains a structured pending-confirmation field for unresolved premises with their conditional grades. The six sources declare no license and serve as gap signals only; their static-analysis scripts are not imported — tool choice stays with the target repository per `R05`.

- Extend `pr-review` §5 item 2 with schema and data-migration checks: the destructive-DDL surface (dropped or renamed columns and tables, type narrowing, not-null backfills), whether rollout order permits a two-phase expansion with old and new code, whether the migration can roll back or is explicitly marked irreversible, and long-transaction, lock and timeout risk. The gap was signaled by a local expert package's data-migration reviewer; that source declares no license and was used as a signal only.

- Require the `task-issue` readiness checklist to see duplicate-submission/uniqueness-constraint cases and, when the task touches an authorization surface, privilege-escalation samples in every acceptance matrix. The gap was identified by comparing a local expert's seven-category test-case design; that source declares no license and was used as a signal only.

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

## v0.1.0 - 2026-11-27

- Import the maintainer-provided requirement / task-handoff, Python-to-Rust migration and pull-request review workflows as the first three skills (`task-issue-harness`, `py2rust`, `pr-review`) with bilingual project documentation (#1).
- Add assertion audits, verification loops and record-once replay to `py2rust` (#2).
- Align the implementation replay step with the baseline capture rule (#3).

Released as the `v0.1.0` tag from `main`; this does not imply real-task acceptance.

Released as `v0.1.1` from `main`; this does not imply real-task acceptance.
