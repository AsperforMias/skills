# SPDX-License-Identifier: Apache-2.0
"""Check the validator against broken distributable skill packages."""

import io
import sys
import tempfile
import unittest
from collections import Counter
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import yaml

from scripts.validate import (
    entrypoint_case_mismatch,
    is_markdown,
    main,
    skill_entrypoints,
    validate,
)


class PackageValidationTests(unittest.TestCase):
    # Kept out of individual bodies so rewriting SKILL.md cannot orphan references/details.md.
    REFERENCE = "Read [details](references/details.md).\n"

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.skill = self.root / "sample-skill"
        self.skill.mkdir()
        self.write_skill()
        (self.skill / "references").mkdir()
        (self.skill / "references/details.md").write_text("# Details\n", encoding="utf-8")
        (self.skill / "LICENSE").write_text("Apache License\nVersion 2.0\n", encoding="utf-8")
        (self.root / "LICENSE").write_bytes((self.skill / "LICENSE").read_bytes())
        (self.skill / "NOTICE").write_text("Sample contributors\n", encoding="utf-8")

    def write_skill(self, body="", reference=REFERENCE):
        (self.skill / "SKILL.md").write_text(
            "---\nname: sample-skill\ndescription: Use when testing a package.\n"
            "license: Apache-2.0\n---\n\n# Sample\n\n" + reference + body,
            encoding="utf-8",
        )

    def test_self_contained_package_is_valid(self):
        self.assertEqual([], validate(self.root))

    def test_missing_reference_is_reported(self):
        (self.skill / "references/details.md").unlink()
        self.assertTrue(any("details.md" in error for error in validate(self.root)))

    def test_sibling_dependency_is_not_portable(self):
        (self.root / "shared.md").write_text("# Shared\n", encoding="utf-8")
        self.write_skill("Read [shared](../shared.md).\n")
        self.assertTrue(any("escapes skill" in error for error in validate(self.root)))

    def test_frontmatter_must_match_install_directory(self):
        entry = self.skill / "SKILL.md"
        entry.write_text(
            entry.read_text(encoding="utf-8").replace("name: sample-skill", "name: another-skill"),
            encoding="utf-8",
        )
        self.assertTrue(any("directory" in error for error in validate(self.root)))

    def test_unclosed_fence_is_reported(self):
        self.write_skill("```text\nunclosed\n")
        self.assertTrue(any("fence" in error for error in validate(self.root)))

    def test_example_links_in_code_are_not_resolved(self):
        self.write_skill(
            "```markdown\n[output](future-report.md)\n```\n"
            'Call `attributes["execute"](revision)` or show `[example](future.md)`.\n'
        )
        errors = validate(self.root)
        # Only future-report.md and future.md would show up here if fenced or inline code were read.
        self.assertEqual([], [error for error in errors if "future" in error])

    def test_standalone_package_needs_license(self):
        (self.skill / "LICENSE").unlink()
        self.assertTrue(any("LICENSE" in error for error in validate(self.root)))

    def test_duplicate_explicit_anchor_is_reported(self):
        self.write_skill('<a id="r-pc45"></a>\n\nFirst\n\n<a id="r-pc45"></a>\n\nSecond\n')
        self.assertTrue(any("duplicate anchor" in error for error in validate(self.root)))

    def test_anchor_documented_in_code_is_not_an_anchor(self):
        for example in (
            'Write `<a id="exp-999"></a>` before the entry.\n',
            '```html\n<a id="exp-999"></a>\n```\n',
            '    <a id="exp-999"></a>\n',
        ):
            with self.subTest(example=example):
                (self.skill / "references/details.md").write_text(
                    "# Details\n\n" + example, encoding="utf-8"
                )
                self.write_skill("Read [entry](references/details.md#exp-999).\n")
                self.assertTrue(
                    any("missing explicit anchor" in error for error in validate(self.root))
                )

    def test_anchor_in_prose_is_found_in_any_container(self):
        for anchor in (
            '<a id="exp-999"></a>\n',
            'Entry <a id="exp-999"></a> text.\n',
            '> <a id="exp-999"></a>\n',
            '- item <a id="exp-999"></a>\n',
        ):
            with self.subTest(anchor=anchor):
                (self.skill / "references/details.md").write_text(
                    "# Details\n\n" + anchor, encoding="utf-8"
                )
                self.write_skill("Read [entry](references/details.md#exp-999).\n")
                self.assertEqual([], validate(self.root))

    def test_anchor_example_in_inline_code_is_not_a_duplicate(self):
        self.write_skill('<a id="r-pc45"></a>\n\nAnchors look like `<a id="r-pc45"></a>`.\n')
        self.assertEqual([], validate(self.root))

    def test_fences_in_nested_containers_are_closed(self):
        for body in (
            "> > ```\n> > code\n> > ```\n",
            ">> ```\n>> code\n>> ```\n",
            "> - ```\n>   code\n>   ```\n",
            "- item\n\n  ~~~~\n  ```\n  ~~~~\n",
        ):
            with self.subTest(body=body):
                self.write_skill(body)
                self.assertEqual([], validate(self.root))

    def test_fence_closed_only_by_its_own_marker(self):
        for body in (
            "````text\nexample\n```\n",
            "~~~text\nexample\n```\n",
            "> ```text\n> example\n",
            "```",
        ):
            with self.subTest(body=body):
                self.write_skill(body)
                self.assertTrue(any("fence" in error for error in validate(self.root)))

    def test_tab_in_fenced_code_is_allowed(self):
        self.write_skill("```go\nfunc f() {\n\treturn\n}\n```\n")
        self.assertEqual([], validate(self.root))

    def test_tab_outside_fenced_code_is_reported(self):
        for body in ("Path C:\temp here.\n", "Path `C:\temp` here.\n"):
            with self.subTest(body=body):
                self.write_skill(body)
                self.assertTrue(any("literal TAB" in error for error in validate(self.root)))

    def test_wrong_rule_anchor_is_reported(self):
        self.write_skill("Read [rule](references/details.md#r-pc45-02).\n")
        self.assertTrue(any("missing explicit anchor" in error for error in validate(self.root)))

    def test_supported_markdown_links_cannot_hide_missing_files(self):
        for body in (
            'Read [details](references/missing.md "optional title").\n',
            "Read [details][ref].\n\n[ref]: references/missing.md\n",
            "Read [details](<references/missing file.md>).\n",
        ):
            with self.subTest(body=body):
                self.write_skill(body)
                self.assertTrue(any("missing" in error for error in validate(self.root)))

    def test_machine_paths_are_not_portable_links(self):
        for target in ("file:///C:/notes.md", "C:/notes.md", "/tmp/notes.md"):
            with self.subTest(target=target):
                self.write_skill(f"Read [notes]({target}).\n")
                self.assertTrue(any("portable" in error for error in validate(self.root)))

    def test_license_drift_is_reported(self):
        (self.skill / "LICENSE").write_text("Truncated license\n", encoding="utf-8")
        self.assertTrue(any("LICENSE differs" in error for error in validate(self.root)))

    def test_invalid_skill_contract_fields_are_reported(self):
        valid = (self.skill / "SKILL.md").read_text(encoding="utf-8")
        for original, replacement in (
            ("license: Apache-2.0", "license: Apache-2.0\nunsupported: true"),
            ("Use when testing a package.", "Use <unfinished> instructions."),
            ("# Sample", "# Sample\n\n[TODO: replace the generated scaffold]"),
        ):
            with self.subTest(replacement=replacement):
                (self.skill / "SKILL.md").write_text(
                    valid.replace(original, replacement), encoding="utf-8"
                )
                self.assertTrue(validate(self.root))

    def test_malformed_ui_metadata_is_reported_without_crashing(self):
        ui = self.skill / "agents/openai.yaml"
        ui.parent.mkdir()
        for config in (
            [],
            {"interface": {"default_prompt": ["$sample-skill"], "short_description": "x" * 30}},
            {"interface": {"default_prompt": "$sample-skill", "short_description": ["x"] * 30}},
        ):
            with self.subTest(config=config):
                ui.write_text(yaml.safe_dump(config), encoding="utf-8")
                self.assertTrue(validate(self.root))

    def test_each_markdown_document_is_read_once(self):
        # One scan for the whole repository: the document loop, the reachability walk and the
        # explicit-anchor check share it, so every Markdown document — the entrypoint parsed
        # for frontmatter and targeted twice by links included — is decoded exactly once.
        (self.skill / "references/details.md").write_text(
            '<a id="r-pc45-02"></a>\n\nText.\n\n<a id="r-pc45-03"></a>\n', encoding="utf-8"
        )
        (self.skill / "references/data.txt").write_text('id="exp-7"\n', encoding="utf-8")
        self.write_skill(
            "Read [a](references/details.md#r-pc45-02) and [b](references/details.md#r-pc45-03), "
            "then [c](references/data.txt#exp-7) and [d](references/data.txt#exp-7).\n",
            reference="",
        )
        # `wraps` cannot bind a patched class attribute, so autospec passes the path explicitly
        # while side_effect keeps the real read.
        with mock.patch.object(
            Path, "read_text", autospec=True, side_effect=Path.read_text
        ) as read_text:
            self.assertEqual([], validate(self.root))
        reads = Counter(
            call.args[0] for call in read_text.call_args_list if is_markdown(call.args[0])
        )
        self.assertEqual(
            sorted(
                [
                    (self.skill / "SKILL.md").resolve(),
                    (self.skill / "references/details.md").resolve(),
                ]
            ),
            sorted(reads),
        )
        for path, count in reads.items():
            self.assertEqual(1, count, f"{path} was decoded {count} times")

    def test_non_string_frontmatter_key_is_reported_without_crashing(self):
        # YAML parses `1: stray` into an int key. Comparing it against the allowed string
        # keys raised TypeError past the validator's handler, dropping every other finding.
        (self.skill / "SKILL.md").write_text(
            "---\nname: sample-skill\ndescription: Use when testing a package.\n"
            "license: Apache-2.0\n1: stray\n---\n\n" + self.REFERENCE,
            encoding="utf-8",
        )
        (self.skill / "references/unused.md").write_text("# Unused\n", encoding="utf-8")
        errors = validate(self.root)
        self.assertIn("sample-skill/SKILL.md: unsupported frontmatter fields: 1", errors)
        self.assertTrue(
            any("unreferenced" in error and "unused.md" in error for error in errors), errors
        )

    def test_unreferenced_file_is_reported(self):
        (self.skill / "references/unused.md").write_text("# Unused\n", encoding="utf-8")
        self.assertTrue(
            any("unreferenced" in error and "unused.md" in error for error in validate(self.root))
        )

    def test_interpreter_cache_is_not_reported_as_unreferenced(self):
        # Running the skill's own scripts (preflight.py imports _config) writes
        # __pycache__ next to the sources; the validator must not call its own
        # tooling cache an orphan the next time it runs.
        cache = self.skill / "references/__pycache__"
        cache.mkdir()
        (cache / "_config.cpython-312.pyc").write_bytes(b"\x00")
        self.assertEqual([], [e for e in validate(self.root) if "unreferenced" in e])

    def test_link_to_hidden_entry_is_reported(self):
        # The target exists, so the archive build used to fail with "missing link target"
        # for a file that is present: the real defect is that hidden entries are never
        # distributed. Report that here, before packaging.
        (self.skill / "references/.internal").mkdir()
        (self.skill / "references/.internal/guide.md").write_text("# Guide\n", encoding="utf-8")
        self.write_skill("Read [guide](references/.internal/guide.md).\n", reference=self.REFERENCE)
        errors = validate(self.root)
        self.assertIn(
            "sample-skill/SKILL.md: link target is a hidden entry and is not distributed: "
            "references/.internal/guide.md",
            errors,
        )
        self.assertFalse(any("unreferenced" in error for error in errors))

    def test_repository_github_documents_are_scanned(self):
        # The root-level exception still holds: collaboration documents in the repository's
        # own `.github` are read and their local links are checked.
        (self.root / ".github").mkdir()
        (self.root / ".github/notes.md").write_text("Read [g](docs/gone.md).\n", encoding="utf-8")
        errors = validate(self.root)
        self.assertTrue(
            any(".github/notes.md: missing link target" in error for error in errors), errors
        )

    def test_transitive_reference_is_not_unreferenced(self):
        (self.skill / "references/deep.md").write_text("# Deep\n", encoding="utf-8")
        (self.skill / "references/details.md").write_text(
            'Read [deep](deep.md "detail").\n', encoding="utf-8"
        )
        self.assertEqual([], validate(self.root))

    def test_distribution_metadata_needs_no_inbound_link(self):
        ui = self.skill / "agents/openai.yaml"
        ui.parent.mkdir()
        ui.write_text(
            yaml.safe_dump(
                {
                    "interface": {
                        "default_prompt": "$sample-skill review this package",
                        "short_description": "Validate one sample skill package.",
                    }
                }
            ),
            encoding="utf-8",
        )
        self.assertEqual([], validate(self.root))

    def test_files_mentioned_only_in_prose_need_a_link(self):
        (self.skill / "scripts").mkdir()
        (self.skill / "scripts/run.sh").write_text("#!/bin/sh\n", encoding="utf-8")
        self.write_skill("Run `scripts/run.sh` or `./scripts/run.sh` to build.\n")
        self.assertTrue(
            any("run.sh" in error and "unreferenced" in error for error in validate(self.root))
        )

    def test_link_case_must_match_disk_name(self):
        (self.skill / "references/details.md").unlink()
        (self.skill / "references/Guide.md").write_text("# Guide\n", encoding="utf-8")
        self.write_skill("Read [guide](references/guide.md).\n", reference="")
        errors = validate(self.root)
        # One and the same error on case-sensitive and case-insensitive filesystems.
        self.assertEqual(1, len(errors))
        self.assertTrue("on-disk name" in errors[0] and "Guide.md" in errors[0])

    def test_directory_link_without_entry_document_is_reported_once(self):
        (self.skill / "references/other.md").write_text("# Other\n", encoding="utf-8")
        self.write_skill("Read [refs](references/).\n", reference="")
        errors = validate(self.root)
        # One defect, one error. The files inside are accounted for by the unresolved
        # directory, so they no longer surface again as unreferenced: the reader was pointed
        # at the directory, and the defect is that the directory has no landing document.
        self.assertEqual(
            ["sample-skill/SKILL.md: directory link has no index.md or SKILL.md: references/"],
            errors,
        )

    def test_directory_link_resolves_to_entry_document(self):
        (self.skill / "references/index.md").write_text("# Index\n", encoding="utf-8")
        self.write_skill("Read [refs](references/).\n")
        self.assertEqual([], validate(self.root))

    def test_directory_link_anchor_is_checked_in_entry_document(self):
        (self.skill / "references/index.md").write_text(
            '<a id="r-pc45-02"></a>\n\nRule.\n', encoding="utf-8"
        )
        self.write_skill("Read [rule](references/#r-pc45-02).\n")
        self.assertEqual([], validate(self.root))

    def test_undecodable_markdown_is_reported_without_crashing(self):
        (self.skill / "references/legacy.md").write_bytes(b"# caf\xe9\n")
        self.write_skill("Read [legacy](references/legacy.md).\n")
        errors = validate(self.root)
        self.assertEqual(1, len(errors))
        self.assertTrue("codec" in errors[0])

    def test_missing_segment_cancelled_by_dotdot_is_not_reported(self):
        self.write_skill("Read [details](unused/../references/details.md).\n", reference="")
        self.assertEqual([], validate(self.root))

    def test_uppercase_markdown_suffix_is_validated_on_every_platform(self):
        (self.skill / "references/legacy.MD").write_bytes(b"# caf\xe9\n")
        self.write_skill("Read [legacy](references/legacy.MD).\n")
        errors = validate(self.root)
        self.assertEqual(1, len(errors))
        self.assertTrue("codec" in errors[0])

    def test_backslash_separator_is_rejected_on_every_platform(self):
        # Windows would resolve this; POSIX would not. One verdict everywhere, or the
        # same tree passes one CI leg and fails the other.
        self.write_skill("Read [details](references\\details.md).\n")
        errors = validate(self.root)
        self.assertEqual(1, len(errors))
        self.assertTrue("backslash separator" in errors[0])

    def test_undecodable_license_is_reported_without_crashing(self):
        (self.skill / "LICENSE").write_bytes(b"Apache License\n\xe9 2.0\n")
        errors = validate(self.root)
        self.assertEqual(1, len(errors))
        self.assertTrue("codec" in errors[0])

    def test_undecodable_root_license_is_reported_without_crashing(self):
        (self.root / "LICENSE").write_bytes(b"\xe9\n")
        errors = validate(self.root)
        self.assertEqual(1, len(errors))
        self.assertTrue("codec" in errors[0])

    def test_dangling_symlink_is_a_missing_target(self):
        dangling = self.skill / "references/gone.md"
        try:
            dangling.symlink_to(self.skill / "references/absent.md")
        except (OSError, NotImplementedError):
            self.skipTest("symlinks are unavailable here")
        self.write_skill("Read [gone](references/gone.md).\n", reference="")
        errors = validate(self.root)
        self.assertTrue(
            any("missing link target" in error and "gone.md" in error for error in errors),
            f"dangling symlink was not reported as missing: {errors}",
        )

    def test_missing_root_directory_is_reported_without_crashing(self):
        errors = validate(self.root / "absent")
        self.assertEqual(1, len(errors))
        self.assertTrue("not a directory" in errors[0])

    def test_undecodable_entrypoint_skips_reachability(self):
        (self.skill / "SKILL.md").write_bytes(b"---\nname: sample-skill\n---\n\n# caf\xe9\n")
        errors = validate(self.root)
        self.assertTrue(any("codec" in error for error in errors))
        self.assertFalse(any("unreferenced" in error for error in errors))

    def test_pass_count_uses_the_validated_entrypoints(self):
        # A hidden directory holding a SKILL.md used to be reported as a package by the
        # PASS counter while validation never looked at it.
        draft = self.root / ".draft"
        draft.mkdir()
        (draft / "SKILL.md").write_text(
            "---\nname: draft\ndescription: Draft skill\nlicense: Apache-2.0\n---\n",
            encoding="utf-8",
        )
        self.assertEqual([self.skill / "SKILL.md"], skill_entrypoints(self.root))
        self.assertEqual([], validate(self.root))
        output = io.StringIO()
        with (
            mock.patch.object(sys, "argv", ["validate.py", "--root", str(self.root)]),
            redirect_stdout(output),
        ):
            self.assertEqual(0, main())
        self.assertIn("PASS: 1 skill packages", output.getvalue())

    def test_pass_line_names_the_readme_check_only_when_it_ran(self):
        # A PASS line that names a check the run skipped cannot be used as evidence that the
        # check ran, so the wording follows whether the README announced any package.
        def pass_line():
            output = io.StringIO()
            with (
                mock.patch.object(sys, "argv", ["validate.py", "--root", str(self.root)]),
                redirect_stdout(output),
            ):
                self.assertEqual(0, main())
            return output.getvalue()

        self.assertNotIn("README coverage", pass_line())
        (self.root / "README.md").write_text(
            "| [sample](sample-skill/SKILL.md) |\n", encoding="utf-8"
        )
        self.assertIn("README coverage", pass_line())

    def test_lowercase_entrypoint_is_not_an_entrypoint_on_any_platform(self):
        # `skill.md` differs from `SKILL.md` by case only. The glob used to match it on a
        # case-insensitive filesystem and hand back a `SKILL.md` path that the scan never
        # held, so the frontmatter check was skipped silently; on Linux the same tree was
        # reported as a missing entrypoint. Both platforms must report the same defect.
        (self.skill / "SKILL.md").unlink()
        (self.skill / "skill.md").write_text(
            "---\nname: wrong\ndescription: Use when testing a package.\n"
            "license: Apache-2.0\nunsupported: true\n---\n\n" + self.REFERENCE,
            encoding="utf-8",
        )
        errors = validate(self.root)
        self.assertIn("sample-skill: entrypoint case differs: skill.md", errors)
        self.assertFalse(any("missing SKILL.md entrypoint" in error for error in errors), errors)
        self.assertFalse(any("frontmatter" in error for error in errors), errors)
        self.assertEqual([], skill_entrypoints(self.root))
        self.assertEqual("skill.md", entrypoint_case_mismatch(self.skill))

    def test_exact_entrypoint_name_is_matched_exactly(self):
        self.assertEqual([self.skill / "SKILL.md"], skill_entrypoints(self.root))
        self.assertIsNone(entrypoint_case_mismatch(self.skill))
        self.assertEqual([], validate(self.root))

    def test_mis_cased_distribution_files_are_reported(self):
        # A file named `license` is absent on Linux and present on macOS. Judging the name
        # exactly gives one verdict on both, and one error instead of an orphan report too.
        for name, on_disk in (("LICENSE", "license"), ("NOTICE", "notice")):
            with self.subTest(name=name):
                (self.skill / name).rename(self.skill / on_disk)
                errors = validate(self.root)
                (self.skill / on_disk).rename(self.skill / name)
                self.assertEqual(
                    [f"sample-skill: {name} case differs from on-disk spelling: {on_disk}"],
                    errors,
                )

    def test_mis_cased_ui_metadata_is_reported(self):
        agents = self.skill / "agents"
        agents.mkdir()
        (agents / "openai.yaml").write_text(
            yaml.safe_dump(
                {
                    "interface": {
                        "default_prompt": "$sample-skill review this package",
                        "short_description": "Validate one sample skill package.",
                    }
                }
            ),
            encoding="utf-8",
        )
        (agents / "openai.yaml").rename(agents / "OpenAI.yaml")
        # The metadata itself is fine; only its spelling would keep the host from reading it.
        self.assertEqual(
            [
                "sample-skill: agents/openai.yaml case differs from on-disk spelling: "
                "agents/OpenAI.yaml"
            ],
            validate(self.root),
        )

    def test_mis_cased_marker_directory_is_reported_as_a_spelling(self):
        # `References/` carries the marker name only by case. Counting it as a marker made
        # `missing SKILL.md entrypoint` appear where case is folded alone; ignoring it moved
        # the silence to every platform instead. The spelling is what both platforms agree on.
        stray = self.root / "not-a-skill" / "References"
        stray.mkdir(parents=True)
        (stray / "notes.md").write_text("# Notes\n", encoding="utf-8")
        self.assertEqual(
            ["not-a-skill: marker directory case differs from on-disk spelling: References"],
            validate(self.root),
        )

    def test_package_must_be_announced_in_readme(self):
        another = self.root / "another-skill"
        another.mkdir()
        (another / "SKILL.md").write_text(
            "---\nname: another-skill\ndescription: Use when testing another package.\n"
            "license: Apache-2.0\n---\n\n# Another\n",
            encoding="utf-8",
        )
        for name in ("LICENSE", "NOTICE"):
            (another / name).write_bytes((self.skill / name).read_bytes())
        readme = self.root / "README.md"
        # A README that links no package is not a package index, so it is left alone.
        readme.write_text("# Repository\n\nNothing about skills.\n", encoding="utf-8")
        self.assertEqual([], validate(self.root))
        readme.write_text("| [sample](sample-skill/SKILL.md) |\n", encoding="utf-8")
        self.assertEqual(
            ["another-skill: skill package is not announced in README.md"],
            validate(self.root),
        )
        readme.write_text(
            "| [sample](sample-skill/SKILL.md) | [another](another-skill/SKILL.md) |\n",
            encoding="utf-8",
        )
        self.assertEqual([], validate(self.root))
        # Mentioning the package by a file inside it announces it too: the check is that the
        # README names the package, not that it names one particular file of it.
        readme.write_text(
            "| [sample](sample-skill/references/details.md) | [another](another-skill/SKILL.md) |\n",
            encoding="utf-8",
        )
        self.assertEqual([], validate(self.root))

    def test_package_must_be_announced_in_readme_cn_too(self):
        # The Chinese README carries the same package table; a package added to README.md
        # alone used to pass while README_CN.md never mentioned it.
        another = self.root / "another-skill"
        another.mkdir()
        (another / "SKILL.md").write_text(
            "---\nname: another-skill\ndescription: Use when testing another package.\n"
            "license: Apache-2.0\n---\n\n# Another\n",
            encoding="utf-8",
        )
        for name in ("LICENSE", "NOTICE"):
            (another / name).write_bytes((self.skill / name).read_bytes())
        both = "| [sample](sample-skill/SKILL.md) | [another](another-skill/SKILL.md) |\n"
        (self.root / "README.md").write_text(both, encoding="utf-8")
        readme_cn = self.root / "README_CN.md"
        readme_cn.write_text("| [sample](sample-skill/SKILL.md) |\n", encoding="utf-8")
        self.assertEqual(
            ["another-skill: skill package is not announced in README_CN.md"],
            validate(self.root),
        )
        readme_cn.write_text(both, encoding="utf-8")
        self.assertEqual([], validate(self.root))
        # Like README.md, a README_CN.md that links no package is not a package index.
        readme_cn.write_text("# 仓库\n", encoding="utf-8")
        self.assertEqual([], validate(self.root))

    def test_directory_link_without_an_entry_document_still_announces_the_package(self):
        # The README does mention this package. The missing landing document is the link
        # check's finding; repeating it as `not announced` would state something untrue.
        another = self.root / "another-skill"
        (another / "references").mkdir(parents=True)
        (another / "references/details.md").write_text("# Details\n", encoding="utf-8")
        (another / "SKILL.md").write_text(
            "---\nname: another-skill\ndescription: Use when testing another package.\n"
            "license: Apache-2.0\n---\n\nRead [details](references/details.md).\n",
            encoding="utf-8",
        )
        for name in ("LICENSE", "NOTICE"):
            (another / name).write_bytes((self.skill / name).read_bytes())
        (self.root / "README.md").write_text(
            "| [sample](sample-skill/SKILL.md) | [another](another-skill/references/) |\n",
            encoding="utf-8",
        )
        self.assertEqual(
            ["README.md: directory link has no index.md or SKILL.md: another-skill/references/"],
            validate(self.root),
        )

    def test_absent_optional_file_is_not_reported_as_mis_cased(self):
        # A mis-cased `Agents/` directory matches the optional UI path by case only. The walk
        # now reaches the file, so an absent `openai.yaml` stays absent instead of being
        # reported as a mis-cased one.
        agents = self.skill / "Agents"
        agents.mkdir()
        (agents / "notes.md").write_text("# Notes\n", encoding="utf-8")
        self.write_skill("Read [notes](Agents/notes.md).\n")
        self.assertEqual([], validate(self.root))

    def test_mis_cased_root_license_is_reported(self):
        # Skipping the comparison silently also hid this: the same tree compared licenses on
        # macOS and skipped the comparison on Linux.
        (self.root / "LICENSE").rename(self.root / "license")
        self.assertEqual(
            ["LICENSE case differs from on-disk spelling: license"], validate(self.root)
        )

    def test_a_separate_mis_cased_file_is_still_reported(self):
        # `LICENSE` and `license` coexist only where case matters. The spelling exemption
        # covers the file the distribution check rejected, not every file whose name folds
        # to the same string.
        probe = self.skill / "case-probe"
        probe.write_text("", encoding="utf-8")
        folds = (self.skill / "CASE-PROBE").exists()
        probe.unlink()
        if folds:
            self.skipTest("this filesystem folds case, so both spellings cannot coexist")
        (self.skill / "license").write_text("Extra copy\n", encoding="utf-8")
        self.assertEqual(["sample-skill: unreferenced file: license"], validate(self.root))

    def test_skill_directory_without_entrypoint_is_reported(self):
        (self.skill / "SKILL.md").unlink()
        another = self.root / "another-skill"
        another.mkdir()
        (another / "SKILL.md").write_text(
            "---\nname: another-skill\ndescription: Example\nlicense: Apache-2.0\n---\n",
            encoding="utf-8",
        )
        for name in ("LICENSE", "NOTICE"):
            (another / name).write_bytes((self.skill / name).read_bytes())
        self.assertTrue(
            any("sample-skill" in error and "SKILL.md" in error for error in validate(self.root))
        )


if __name__ == "__main__":
    unittest.main()
