#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Validate portable skill packages and local Markdown links without network access."""

import argparse
import re
import subprocess
from collections import Counter
from pathlib import Path, PurePosixPath, PureWindowsPath
from typing import NamedTuple
from urllib.parse import unquote, urlsplit

import yaml
from markdown_it import MarkdownIt

MARKDOWN = MarkdownIt("commonmark")
# Inspect rejected URI schemes as data too; this parser never renders or fetches links.
MARKDOWN.validateLink = lambda _url: True

# Files this validator requires for standalone distribution, so they need no inbound link.
REQUIRED_DISTRIBUTION_FILES = ("LICENSE", "NOTICE")
# Optional UI metadata that the host reads directly, so it needs no inbound link either.
OPTIONAL_UI_FILE = "agents/openai.yaml"
UNREFERENCED_ALLOWED = frozenset({*REQUIRED_DISTRIBUTION_FILES, OPTIONAL_UI_FILE})

# Subdirectories that mark a directory as a skill package missing its entrypoint.
MARKER_DIRECTORIES = ("references", "agents", "assets")

# Repository-level documents live in `.github` too. That directory is hidden on disk, so the
# scan keeps it in view; inside a package the same name stays excluded, because a package
# ships what its entrypoint references and nothing else.
REPOSITORY_VISIBLE_HIDDEN = frozenset({".github"})

# Outcomes of resolving one Markdown destination. Both the link loop and the reachability
# walk go through resolve_link, so they cannot drift apart.
REMOTE = "remote"
NONPORTABLE = "nonportable"
SEPARATOR = "separator"
ESCAPES = "escapes"
MISSING = "missing"
NO_ENTRY = "no entry document"
OK = "ok"


class Link(NamedTuple):
    status: str
    target: Path | None = None
    # On-disk spelling of the first path component whose case differs from the link.
    mismatch: str | None = None


def markdown_links(text):
    for token in MARKDOWN.parse(text):
        for child in token.children or []:
            if child.type == "link_open":
                yield child.attrGet("href")
            elif child.type == "image":
                yield child.attrGet("src")


# Container markers a fence closer can carry: blockquote markers at any depth, with the
# indentation a list item adds. List markers never appear on a closer line.
CONTAINER_PREFIX = re.compile(r"(?:[ \t]*>)*[ \t]*")
ANCHOR = re.compile(r'<a\s+id=["\']([^"\']+)["\']')


def fence_closed(token, lines):
    """Tell whether a fence token ends on a closer of its own kind.

    markdown-it extends an unclosed fence to the end of its container, so the token range
    alone does not say whether a closer was found. A closer uses the opener's character,
    is at least as long, and may carry only blockquote markers and indentation.
    """
    start, end = token.map
    if end - start < 2 or end > len(lines):
        return False
    tail = CONTAINER_PREFIX.sub("", lines[end - 1], count=1).rstrip(" \t")
    marker = token.markup
    return len(tail) >= len(marker) and tail == marker[0] * len(tail)


def prose_lines(text):
    """Exclude fenced examples so their illustrative paths are not treated as inputs.

    Fence ranges come from the markdown-it tokens instead of a line-start regex: under
    CommonMark, a fence indented four spaces is an indented code block, and a fence
    inside a blockquote or a list item carries a prefix a line-start regex never matches
    (so it both misses exclusion and mis-reads closers). A fence the document never
    closes is still an error.
    """
    lines = text.splitlines()
    excluded = set()
    for token in MARKDOWN.parse(text):
        if token.type != "fence" or not token.map:
            continue
        start, end = token.map
        excluded.update(range(start, min(end, len(lines))))
        if not fence_closed(token, lines):
            raise ValueError("unclosed Markdown fence")
    for i, line in enumerate(lines):
        if i not in excluded:
            yield line


def explicit_anchors(text):
    """List the `<a id="...">` anchors a reader can land on, in document order.

    Only HTML the renderer emits counts: an anchor written inside a fenced example, an
    indented code block or an inline code span is documentation of an anchor, not one.
    """
    anchors = []
    for token in MARKDOWN.parse(text):
        if token.type == "html_block":
            anchors.extend(ANCHOR.findall(token.content))
        elif token.type == "inline":
            for child in token.children or ():
                if child.type == "html_inline":
                    anchors.extend(ANCHOR.findall(child.content))
    return anchors


def disk_entry(directory, name):
    """Return (child, on-disk spelling) for name, matching case-insensitively.

    Comparing directory entries instead of calling exists() keeps the verdict identical on
    case-sensitive and case-insensitive filesystems.
    """
    try:
        children = {child.name: child for child in directory.iterdir()}
    except OSError:
        return None, None
    if name in children:
        return children[name], None
    for spelling, child in children.items():
        if spelling.casefold() == name.casefold():
            return child, spelling
    return None, None


def normalized_parts(path):
    """Split a link path, dropping `.` and cancelling `name/..` lexically.

    A component that does not exist still cancels a following `..`, so the walk never
    fails on a segment the reader never visits.
    """
    parts = []
    for part in PurePosixPath(path).parts:
        if part in ("", "."):
            continue
        if part == ".." and parts and parts[-1] != "..":
            parts.pop()
        else:
            parts.append(part)
    return parts


def disk_path(base, path):
    """Resolve a link path under base; report the first component spelled with wrong case."""
    current = base
    mismatch = None
    for part in normalized_parts(path):
        if part == "..":
            current = current.parent
            continue
        child, spelling = disk_entry(current, part)
        if child is None:
            return None, mismatch
        mismatch = mismatch or spelling
        current = child
    return current, mismatch


def resolve_link(document, destination, boundary):
    """Classify a Markdown destination, resolving it to an existing file inside boundary."""
    parsed = urlsplit(destination)
    path = unquote(parsed.path)
    if (
        parsed.scheme == "file"
        or PureWindowsPath(destination).drive
        or (not parsed.netloc and path.startswith("/"))
    ):
        return Link(NONPORTABLE)
    if parsed.scheme or parsed.netloc:
        return Link(REMOTE)
    if "\\" in path:
        # A backslash separator resolves on Windows and nowhere else, so the same tree
        # would pass one platform's CI and fail the other's.
        return Link(SEPARATOR)
    if not path:
        return Link(OK, document)
    target, mismatch = disk_path(document.parent, path)
    if target is None:
        # The directory walk could not follow every component; judge the resolved path
        # instead of assuming the target is gone.
        target = (document.parent / path).resolve()
        if not target.is_relative_to(boundary):
            return Link(ESCAPES, target)
        if not target.exists():
            return Link(MISSING, target)
        return Link(OK, target)
    if not target.is_dir() and not target.is_file():
        # Listed in the directory but leading nowhere: a dangling symlink, a device or a
        # socket. Missing takes precedence over where the phantom target would resolve to.
        return Link(MISSING, target)
    if not target.resolve().is_relative_to(boundary):
        return Link(ESCAPES, target)
    if target.is_dir():
        for name in ("index.md", "SKILL.md"):
            entry, spelling = disk_entry(target, name)
            if entry is not None and entry.is_file():
                return Link(OK, entry, mismatch or spelling)
        return Link(NO_ENTRY, target, mismatch)
    return Link(OK, target, mismatch)


def is_markdown(path):
    """Treat a Markdown suffix as Markdown on every platform."""
    return path.suffix.lower() == ".md"


def hidden_segment(relative, keep=frozenset()):
    """True when any segment of a path is hidden, unless that segment is in keep.

    Hidden files and directories (`.DS_Store`, `references/.#details.md`, `.draft/`) are
    editor and tooling artifacts. Inside a package they never enter a distribution archive
    and never count as unreferenced files, so an untracked `.DS_Store` cannot block
    packaging.

    `keep` matches at any depth, so a caller that means "only at the top" has to say so:
    `markdown_documents` keeps `.github` for the repository root alone, and the archive
    filter and the unreferenced check keep nothing, so a package's own `.github` stays
    hidden.
    """
    return any(part.startswith(".") and part not in keep for part in Path(relative).parts)


def tooling_artifact(relative):
    """True for interpreter-written caches that appear and disappear between runs.

    `preflight.py` imports `_config`, which writes `__pycache__/*.pyc` next to the
    sources; the unreferenced scan walks the filesystem, so without this exemption a
    validator run right after any skill script reports its own cache as an orphan.
    """
    parts = PurePosixPath(relative).parts
    return "__pycache__" in parts or any(part.endswith(".pyc") for part in parts)


def tracked_hidden_files(root):
    """Tracked paths that contain a hidden segment; empty when git or the repo is absent.

    Every other check deliberately skips hidden paths, so a hidden directory that got
    tracked (`git add .workbuddy` before any ignore rule existed) ships silently: the
    unreferenced scan, the archive builder and packaging all exclude it, and the local
    checks keep passing while the next release tag publishes it. This is the one place
    the scan looks at the index instead of the filesystem. Best effort by design: a
    validator run outside a git clone (for example on an extracted archive) has no index
    to inspect and reports nothing.
    """
    try:
        listing = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=root,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.SubprocessError):
        return []
    names = listing.stdout.decode("utf-8", "replace").split("\0")
    problems = []
    for name in names:
        if not name or not hidden_segment(name):
            continue
        parts = PurePosixPath(name).parts
        if parts[0] == ".github":
            continue
        # Top-level git infrastructure dotfiles are expected to be tracked; a hidden
        # directory such as `.workbuddy/` or any hidden path inside a package is not.
        if len(parts) == 1 and parts[0].startswith(".git"):
            continue
        problems.append(name)
    return sorted(problems)


def skill_entrypoints(root):
    """Return the sorted `SKILL.md` entrypoint of every skill package under root.

    This is the single definition of what counts as a skill package: a hidden directory is
    a draft or a tooling artifact, not a package, so the validator and the archive builder
    cannot disagree about how many packages the tree holds.

    The entrypoint name must match the directory entry exactly. A spelling such as
    `skill.md` is not an entrypoint on any platform; validate reports it separately as
    `entrypoint case differs`, so the verdict does not depend on whether the filesystem
    is case-sensitive. The returned paths are the on-disk paths, never a re-spelled join.
    """
    entries = []
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or directory.name.startswith("."):
            continue
        child, spelling = disk_entry(directory, "SKILL.md")
        if child is not None and child.is_file() and spelling is None:
            entries.append(child)
    return sorted(entries, key=lambda path: path.relative_to(root).as_posix())


def entrypoint_case_mismatch(directory):
    """Return the on-disk spelling of a mis-cased entrypoint such as `skill.md`, else None.

    Only a file whose name differs from `SKILL.md` by case alone counts; the exact name and
    an absent file both return None.
    """
    child, spelling = disk_entry(directory, "SKILL.md")
    if child is not None and child.is_file() and spelling is not None:
        return spelling
    return None


def marker_directory_mismatch(directory):
    """Return the on-disk spelling of a mis-cased marker directory such as `References`.

    A marker carries its name by case alone here. Counting `References/` as a marker made
    `missing SKILL.md entrypoint` appear only where case is folded; ignoring it entirely
    would drop the finding on every platform, which is the same defect with the sign
    flipped. Reporting the spelling gives both platforms one verdict instead.
    """
    for marker in MARKER_DIRECTORIES:
        child, spelling = disk_entry(directory, marker)
        if child is not None and child.is_dir() and spelling is not None:
            return spelling
    return None


def exact_path(base, relative):
    """Resolve a file that must keep its exact spelling; report where it went wrong.

    Returns `(path, None)` on an exact match, else `(None, MISSING)` or
    `(None, "case differs from on-disk spelling: <spelling>")`. Comparing directory entries
    instead of calling `exists()` makes a mis-cased file absent on every platform: without
    this, the same tree passes on a case-insensitive filesystem and fails on Linux, and the
    failure is the one a macOS contributor can never reproduce locally.

    The walk keeps going past a mis-cased component, so absence is decided by the file the
    path ends at. Stopping at the first mismatch would report a spelling defect for an
    optional file that is simply not there, because a mis-cased parent directory such as
    `Agents/` matches the name only by case.
    """
    current = base
    parts = PurePosixPath(relative).parts
    mismatch = None
    for index, part in enumerate(parts):
        child, spelling = disk_entry(current, part)
        if child is None:
            return None, MISSING
        if mismatch is None and spelling is not None:
            mismatch = PurePosixPath(*parts[:index], spelling).as_posix()
        current = child
    if not current.is_file():
        # A directory with that exact name is not the distribution file either.
        return None, MISSING
    if mismatch is not None:
        return None, f"case differs from on-disk spelling: {mismatch}"
    return current, None


def exact_directory(base, name):
    """True when base holds a subdirectory spelled exactly `name`.

    A `References/` directory matches the marker name only by case. Counting it as a marker
    would report `missing SKILL.md entrypoint` on a case-insensitive filesystem and stay
    silent on Linux, so the package verdict would depend on where the tree sits. A link
    into the mis-cased directory is still caught by the link case check.
    """
    child, spelling = disk_entry(base, name)
    return child is not None and spelling is None and child.is_dir()


def mis_cased_distribution_files(package):
    """On-disk paths of distribution files that are present but spelled wrong.

    The distribution checks already report each of these once as a spelling defect, so the
    unreferenced check must not report the same file again as an orphan. Only the exact
    on-disk path is exempt: where case matters, a separate `license` file next to a correct
    `LICENSE` is a different file that nothing references, and it stays reported.
    """
    exempt = set()
    for name in (*REQUIRED_DISTRIBUTION_FILES, OPTIONAL_UI_FILE):
        _, problem = exact_path(package, name)
        if problem is None or problem == MISSING:
            continue
        candidate, _ = disk_path(package, name)
        if candidate is not None and candidate.is_file():
            exempt.add(candidate.relative_to(package).as_posix())
    return exempt


def markdown_documents(root):
    """Every Markdown document the validator reads, hidden paths excluded.

    `.github` is the sole exception, and only as the first segment under the repository
    root: those are the collaboration documents, and their local links deserve the same
    check as every other document. The same name deeper in the tree, such as a package's
    own `.github`, is a hidden directory like any other: a package ships what its
    entrypoint references, so that copy is neither scanned nor distributed.
    """
    for path in root.rglob("*"):
        if not path.is_file() or not is_markdown(path):
            continue
        relative = path.relative_to(root)
        first = relative.parts[0] if relative.parts else ""
        keep = REPOSITORY_VISIBLE_HIDDEN if first in REPOSITORY_VISIBLE_HIDDEN else frozenset()
        if hidden_segment(relative, keep=keep):
            continue
        yield path


def scanned_documents(documents):
    """Read and parse each document once, keeping the failure that prevented it.

    The document loop, the reachability walk and the explicit-anchor check share this map,
    so no document is decoded or parsed twice and every check sees the same links.
    """
    scanned = {}
    for path in documents:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, ValueError) as exc:
            scanned[path] = (None, (), exc)
        else:
            scanned[path] = (text, tuple(markdown_links(text)), None)
    return scanned


def anchor_text(target, scanned, cache):
    """Return (text, error) for an explicit-anchor target, reading each target at most once.

    Markdown targets reuse the scan the link check and the reachability walk already did, so
    the anchor check sees the same text as every other check. Targets the scan does not hold
    (non-Markdown files) are read once and kept in cache for the remaining links.
    """
    if target in scanned:
        text, _, error = scanned[target]
        return text, error
    if target not in cache:
        try:
            cache[target] = (target.read_text(encoding="utf-8"), None)
        except (OSError, ValueError) as exc:
            cache[target] = (None, exc)
    return cache[target]


def reachable_files(entry, scanned):
    """Collect files reachable from the entrypoint; None when it cannot be decoded.

    `entry` is the on-disk path skill_entrypoints returned, so the walk never re-spells it.
    """
    entrypoint = entry
    package = entry.parent
    reached = set()
    pending = [entrypoint]
    while pending:
        current = pending.pop()
        if current in reached or not current.is_file():
            continue
        reached.add(current)
        # Files outside this map are not Markdown, so they have nothing to follow.
        _, links, error = scanned.get(current, (None, (), None))
        if error is not None:
            if current == entrypoint:
                return None
            # The document loop reports this decoding error for the same file.
            continue
        for destination in links:
            link = resolve_link(current, destination, package)
            if link.status == OK:
                pending.append(link.target)
            elif link.status == NO_ENTRY:
                # The directory link is reported once, by the link check. Counting its files
                # as unreachable as well would report that one defect once per file and call
                # them orphaned, which is not what went wrong.
                pending.extend(link.target.rglob("*"))
    return reached


def announced_packages(readme, links, entries):
    """Package directories the README links, counting any file inside them.

    The table links an entrypoint, but a README that says "see
    [the protocol](pr-review/references/protocol/index.md)" announces the package too, and
    reporting that as `not announced` states something untrue. Comparing the resolved
    target against the package directory makes every way of mentioning the package count.

    A `NO_ENTRY` target counts as well: the link points at a directory inside the package
    that has no landing document, which the link check already reports. Dropping the
    announcement on top of that would add a second error saying the README never mentioned
    a package it does mention.
    """
    packages = [entry.parent for entry in entries]
    announced = set()
    for destination in links:
        link = resolve_link(readme, destination, readme.parent)
        if link.status not in (OK, NO_ENTRY) or link.target is None:
            continue
        target = link.target.resolve()
        for package in packages:
            if target == package or package.resolve() in target.parents:
                announced.add(package)
    return announced


def readme_announcement(root, entries):
    """The README's announced packages, or None when the check has nothing to compare.

    Reading the README again here is what lets the `PASS` line say whether the cross-check
    ran: one small file, and a `PASS` line that names a check it skipped is worse evidence
    than the extra read costs.

    The root is resolved first because `resolve_link` compares the target's resolved path
    against the boundary: an unresolved root, such as `/tmp/...` behind a symlink, would make
    every link read as `escapes` and silently leave this helper with no announcement.
    """
    root = Path(root).resolve()
    readme, spelling = disk_entry(root, "README.md")
    if readme is None or spelling is not None or not readme.is_file():
        return None
    try:
        text = readme.read_text(encoding="utf-8")
    except (OSError, ValueError):
        return None
    announced = announced_packages(readme, tuple(markdown_links(text)), entries)
    return announced or None


def unannounced_packages(root, entries, scanned, name="README.md"):
    """Skill packages a root README does not link; None when that README announces none.

    The README table is how a reader learns which packages exist, and nothing compared it
    against the tree: a fourth package would ship and be discovered by nobody. The reverse
    direction already fails as a missing link target, so this closes the other half. A
    README that links no package at all is left alone, which keeps the check usable on a
    tree whose README has nothing to do with skills.

    `README_CN.md` carries the same table for Chinese readers and is checked the same way,
    so a package added to one README only cannot ship unannounced in the other.
    """
    readme, spelling = disk_entry(root, name)
    if readme is None or spelling is not None or not readme.is_file():
        return None
    _, links, _ = scanned.get(readme, (None, (), None))
    announced = announced_packages(readme, links, entries)
    if not announced:
        return None
    return [entry.parent.name for entry in entries if entry.parent not in announced]


def validate(root):
    root = Path(root).resolve()
    if not root.is_dir():
        return [f"{root}: not a directory"]
    errors = []
    entries = skill_entrypoints(root)
    errors.extend(f"{name}: hidden path is tracked by git" for name in tracked_hidden_files(root))
    for directory in sorted(root.iterdir()):
        if directory.is_dir() and not directory.name.startswith("."):
            mismatch = entrypoint_case_mismatch(directory)
            if mismatch:
                # Reported instead of `missing SKILL.md entrypoint`: the file is there, only
                # its case is wrong, and it is not an entrypoint on any platform.
                errors.append(f"{directory.name}: entrypoint case differs: {mismatch}")
                continue
            child, spelling = disk_entry(directory, "SKILL.md")
            has_entrypoint = child is not None and child.is_file() and spelling is None
            if not has_entrypoint:
                if any(exact_directory(directory, marker) for marker in MARKER_DIRECTORIES):
                    errors.append(f"{directory.name}: missing SKILL.md entrypoint")
                else:
                    # A marker spelled with the wrong case is still a directory that looks
                    # like a package without an entrypoint. Naming the spelling keeps the
                    # finding on both platforms instead of trading it for the verdict.
                    marker_mismatch = marker_directory_mismatch(directory)
                    if marker_mismatch:
                        errors.append(
                            f"{directory.name}: marker directory case differs "
                            f"from on-disk spelling: {marker_mismatch}"
                        )
    # The root license is what every package copies from, so a mis-cased spelling is
    # reported once here rather than silently skipping the comparison below: before this,
    # the comparison ran on a case-insensitive filesystem and not on Linux.
    repo_license, repo_license_problem = exact_path(root, "LICENSE")
    if repo_license_problem is not None and repo_license_problem != MISSING:
        errors.append(f"LICENSE {repo_license_problem}")
    if not entries:
        return errors + ["No skill entrypoints found"]
    documents = sorted(markdown_documents(root))
    scanned = scanned_documents(documents)
    for entry in entries:
        package = entry.parent
        text, _, _ = scanned.get(entry, (None, (), None))
        # An entrypoint that cannot be decoded is reported once, by the document loop.
        if text is not None:
            try:
                match = re.match(r"\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)", text, re.S)
                if not match:
                    raise ValueError("missing YAML frontmatter")
                meta = yaml.safe_load(match.group(1))
                if not isinstance(meta, dict):
                    raise ValueError("frontmatter must be a mapping")
                allowed = {"name", "description", "license", "allowed-tools", "metadata"}
                if meta.keys() - allowed:
                    # `str()` renders the parsed value, not the on-disk spelling: `true:` is
                    # reported as `True` and `null:` as `None`. Mixed key types still sort and
                    # join, which sorting or joining the raw keys would not be.
                    raise ValueError(
                        "unsupported frontmatter fields: "
                        + ", ".join(sorted(map(str, meta.keys() - allowed)))
                    )
                if meta.get("name") != package.name:
                    raise ValueError("skill name must match its directory")
                if (
                    not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", package.name)
                    or len(package.name) > 64
                ):
                    raise ValueError("invalid skill name")
                description = meta.get("description")
                if (
                    not isinstance(description, str)
                    or not description.strip()
                    or len(description) > 1024
                ):
                    raise ValueError(
                        "description must be a nonempty string of at most 1024 characters"
                    )
                if "<" in description or ">" in description:
                    raise ValueError("description must not contain angle brackets")
                if meta.get("license") != "Apache-2.0":
                    raise ValueError("skill license must declare Apache-2.0")
                if any(
                    re.fullmatch(r"\s*\[TODO:[^\n]*\]\s*", line)
                    for line in prose_lines(text[match.end() :])
                ):
                    raise ValueError("unfinished skill scaffold")
            except (ValueError, yaml.YAMLError) as exc:
                errors.append(f"{entry.relative_to(root).as_posix()}: {exc}")
        distribution = {name: exact_path(package, name) for name in REQUIRED_DISTRIBUTION_FILES}
        for filename, (_, problem) in distribution.items():
            if problem == MISSING:
                errors.append(f"{package.name}: missing {filename} for standalone distribution")
            elif problem is not None:
                errors.append(f"{package.name}: {filename} {problem}")
        license_path, license_problem = distribution["LICENSE"]
        if license_problem is None and repo_license_problem is None:
            texts = {}
            for path in (repo_license, license_path):
                try:
                    texts[path] = path.read_text(encoding="utf-8")
                except (OSError, ValueError) as exc:
                    errors.append(f"{path.relative_to(root).as_posix()}: {exc}")
            if len(texts) == 2 and texts[license_path].strip() != texts[repo_license].strip():
                errors.append(f"{package.name}: LICENSE differs from repository license")
        ui, ui_problem = exact_path(package, OPTIONAL_UI_FILE)
        if ui_problem is not None:
            # Absent stays silent because the file is optional; a mis-cased spelling is not
            # optional, because the host reads this path exactly as written.
            if ui_problem != MISSING:
                errors.append(f"{package.name}: {OPTIONAL_UI_FILE} {ui_problem}")
        else:
            try:
                config = yaml.safe_load(ui.read_text(encoding="utf-8"))
                if not isinstance(config, dict):
                    raise ValueError("UI metadata must be a mapping")
                interface = config["interface"]
                if not isinstance(interface, dict) or any(
                    not isinstance(interface.get(field), str)
                    for field in ("default_prompt", "short_description")
                ):
                    raise ValueError("UI prompt and short description must be strings")
                if f"${package.name}" not in interface["default_prompt"]:
                    raise ValueError("default_prompt must mention the skill")
                if not 25 <= len(interface["short_description"]) <= 64:
                    raise ValueError("short_description must have 25-64 characters")
                policy = config.get("policy", {})
                if not isinstance(policy, dict):
                    raise ValueError("UI policy must be a mapping")
                if policy.get("allow_implicit_invocation", True) is not True:
                    raise ValueError("implicit invocation unexpectedly disabled")
            except (OSError, ValueError, TypeError, KeyError, yaml.YAMLError) as exc:
                errors.append(f"{ui.relative_to(root).as_posix()}: {exc}")
    for readme_name in ("README.md", "README_CN.md"):
        unannounced = unannounced_packages(root, entries, scanned, readme_name)
        if unannounced is not None:
            errors.extend(
                f"{name}: skill package is not announced in {readme_name}" for name in unannounced
            )
    for entry in entries:
        reached = reachable_files(entry, scanned)
        if reached is None:
            continue
        package = entry.parent
        exempt = mis_cased_distribution_files(package)
        if package.is_symlink():
            # A symlinked package directory is invisible on some platforms and would be
            # resolved (or broken) during archive building, so it cannot be a package.
            errors.append(f"{package.name}: skill package directory is a symlink")
        for path in sorted(package.rglob("*")):
            relative = path.relative_to(package).as_posix()
            if path.is_symlink() and not hidden_segment(relative):
                # Packaging rejects symlinks; reporting here makes validate() fail on the
                # same tree instead of letting the failure surface only at package time.
                errors.append(f"{package.name}: distribution contains symlink: {relative}")
                continue
            if not path.is_file() or hidden_segment(relative):
                continue
            if tooling_artifact(relative):
                continue
            if relative in UNREFERENCED_ALLOWED or relative in exempt or path in reached:
                continue
            errors.append(f"{package.name}: unreferenced file: {relative}")
    anchor_cache = {}
    # Markdown link target -> its explicit anchors, or the fence error that hides them.
    target_anchors = {}
    for document in documents:
        relative = document.relative_to(root).as_posix()
        package = next(
            (entry.parent for entry in entries if document.is_relative_to(entry.parent)), None
        )
        text, links, error = scanned[document]
        if error is not None:
            errors.append(f"{relative}: {error}")
            continue
        try:
            lines = list(prose_lines(text))
        except ValueError as exc:
            errors.append(f"{relative}: {exc}")
            continue
        if any("\t" in line for line in lines):
            # A literal TAB outside fenced code is almost always escape corruption (`\t`
            # read as a control character while the source was generated or imported, as
            # in a backslash path). Inline code spans stay checked because such paths are
            # usually written in them; fenced code keeps its TABs (gofmt, Makefiles).
            errors.append(f"{relative}: literal TAB character in Markdown body")
        for anchor, count in Counter(explicit_anchors(text)).items():
            if count > 1:
                errors.append(f"{relative}: duplicate anchor: {anchor}")
        for destination in links:
            link = resolve_link(document, destination, package or root)
            if link.status == REMOTE:
                continue
            if link.status == NONPORTABLE:
                errors.append(f"{relative}: nonportable machine path: {destination}")
            elif link.status == SEPARATOR:
                # Show the separator as written; the parser percent-encodes it as %5C.
                errors.append(
                    f"{relative}: link uses a backslash separator: {unquote(destination)}"
                )
            elif link.status == ESCAPES:
                errors.append(f"{relative}: link escapes skill/repository: {destination}")
            elif link.status == MISSING:
                errors.append(f"{relative}: missing link target: {destination}")
            elif link.status == NO_ENTRY:
                errors.append(
                    f"{relative}: directory link has no index.md or SKILL.md: {destination}"
                )
            else:
                if link.mismatch:
                    errors.append(
                        f"{relative}: link case differs from on-disk name: {destination} "
                        f"(disk: {link.mismatch})"
                    )
                if (
                    package is not None
                    and link.target is not None
                    and link.target.is_relative_to(package)
                    and hidden_segment(link.target.relative_to(package))
                ):
                    # The file is in the tree but never in the archive, so a reader of the
                    # installed package would follow this link into nothing. Report the
                    # distribution gap here instead of letting the archive build fail on a
                    # missing target that is in fact present.
                    errors.append(
                        f"{relative}: link target is a hidden entry and is not distributed: "
                        f"{destination}"
                    )
                    continue
                fragment = urlsplit(destination).fragment
                if re.fullmatch(r"(?:exp-\d+|r-pc\d+(?:-\d+)?)", fragment):
                    body, anchor_error = anchor_text(link.target, scanned, anchor_cache)
                    if anchor_error is not None:
                        errors.append(
                            f"{relative}: {link.target.relative_to(root).as_posix()}: "
                            f"{anchor_error}"
                        )
                    elif is_markdown(link.target):
                        if link.target not in target_anchors:
                            try:
                                list(prose_lines(body))
                            except ValueError as exc:
                                target_anchors[link.target] = exc
                            else:
                                target_anchors[link.target] = set(explicit_anchors(body))
                        anchors = target_anchors[link.target]
                        if isinstance(anchors, ValueError):
                            errors.append(
                                f"{relative}: {link.target.relative_to(root).as_posix()}: {anchors}"
                            )
                            continue
                        if fragment not in anchors:
                            errors.append(f"{relative}: missing explicit anchor: {destination}")
                    elif f'id="{fragment}"' not in body:
                        errors.append(f"{relative}: missing explicit anchor: {destination}")
    return errors


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    args = parser.parse_args()
    errors = validate(args.root)
    for error in errors:
        print(f"ERROR: {error}")
    if errors:
        print(f"Validation failed: {len(errors)} error(s)")
        return 1
    root = args.root.resolve()
    entries = skill_entrypoints(root)
    # Naming a check the run skipped would make the PASS line unusable as evidence, so the
    # wording follows whether the README cross-check actually had anything to compare.
    coverage = " and README coverage" if readme_announcement(root, entries) else ""
    print(
        f"PASS: {len(entries)} skill packages; YAML, distribution files, "
        f"fences, local link targets, unreferenced files{coverage}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
