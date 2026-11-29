<!-- SPDX-License-Identifier: Apache-2.0 -->

# Changelog

[中文](CHANGELOG_CN.md) | English

## v0.1.2 - 2026-11-29

- Reject skill packages that ship files no Markdown link can reach; `LICENSE`, `NOTICE` and `agents/openai.yaml` stay exempt as the distribution files validation itself requires.
- Judge every link once, in one resolver shared by the reachability walk and the link check: a spelling that differs in case from the file on disk is reported as such on every platform, a directory link resolves to `index.md` or `SKILL.md` before anchors are checked, `..` is normalized before the disk is touched, a backslash separator is its own verdict, and a link that leads nowhere (missing file, dangling symlink) is reported missing rather than as an escape.
- Report an undecodable Markdown document, `LICENSE` or entrypoint as one error instead of a traceback that drops every remaining finding.
- Read and parse each document once: the document loop, the reachability walk and the explicit-anchor check share a single scan of the repository, so no Markdown document is decoded twice (the shared root `LICENSE` is still read once per package); the suite grows from 22 to 36 cases.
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
