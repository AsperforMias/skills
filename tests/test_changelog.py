# SPDX-License-Identifier: Apache-2.0
"""Keep each changelog release section closed by its own release line."""

import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHANGELOGS = {
    "CHANGELOG.md": ("## Unreleased", re.compile(r"^Released as (?:the )?`(v[\d.]+)`")),
    "CHANGELOG_CN.md": ("## 未发布", re.compile(r"^已(?:以 |从 `main` 发布为 )`(v[\d.]+)`")),
}
HEADING = re.compile(r"^## (v[\d.]+) - \d{4}-\d{2}-\d{2}$")


def sections(text):
    current, body = None, []
    for line in text.splitlines():
        if line.startswith("## "):
            if current:
                yield current, body
            current, body = line, []
        elif current:
            body.append(line)
    if current:
        yield current, body


class ChangelogStructureTest(unittest.TestCase):
    def test_every_release_section_has_exactly_its_own_release_line(self):
        for name, (unreleased, release_line) in CHANGELOGS.items():
            text = (ROOT / name).read_text(encoding="utf-8")
            heads = [heading for heading, _ in sections(text)]
            self.assertEqual(heads[0], unreleased, name)
            for heading, body in sections(text):
                version = HEADING.match(heading)
                released = [m.group(1) for line in body if (m := release_line.match(line))]
                with self.subTest(changelog=name, section=heading):
                    if version is None:
                        self.assertEqual(released, [])
                    else:
                        self.assertEqual(released, [version.group(1)])

    def test_both_changelogs_list_the_same_releases(self):
        versions = {
            name: [
                m.group(1)
                for line in (ROOT / name).read_text("utf-8").splitlines()
                if (m := HEADING.match(line))
            ]
            for name in CHANGELOGS
        }
        self.assertEqual(versions["CHANGELOG.md"], versions["CHANGELOG_CN.md"])


if __name__ == "__main__":
    unittest.main()
