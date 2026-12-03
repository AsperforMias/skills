#!/usr/bin/env python3
# SPDX-License-Identifier: Apache-2.0
"""Build each skill zip and validate its extracted contents independently."""

import argparse
import hashlib
import os
import shutil
import tempfile
import zipfile
from pathlib import Path

try:
    from scripts.validate import hidden_segment, skill_entrypoints, tooling_artifact, validate
except ModuleNotFoundError as exc:
    if exc.name != "scripts":  # A missing dependency must keep its own name.
        raise
    # `python scripts/package.py` runs from the clone root without the `scripts` package.
    from validate import hidden_segment, skill_entrypoints, tooling_artifact, validate


# Fixed archive metadata: the same tree must produce the same bytes on Linux and Windows,
# so a build timestamp, the host platform or the host permission bits may not leak in.
# Member order is the case-sensitive POSIX path order; members are stored, not deflated.
ARCHIVE_TIMESTAMP = (1980, 1, 1, 0, 0, 0)
ARCHIVE_FILE_MODE = 0o100644 << 16
ARCHIVE_CREATE_SYSTEM = 3  # Unix, recorded identically on every runner.
# Deflate output depends on the zlib behind it: the official Windows Python 3.14 is built
# against zlib-ng, whose bytes differ from zlib, and any other platform or version may differ
# again. A skill package is small (about 1.1 MB uncompressed for all three), so the build
# stores the members and gains byte-for-byte determinism across every matrix leg.
ARCHIVE_COMPRESSION = zipfile.ZIP_STORED


def archive_entry(name):
    """Describe one archive member with metadata that does not depend on the machine."""
    entry = zipfile.ZipInfo(filename=name, date_time=ARCHIVE_TIMESTAMP)
    entry.compress_type = ARCHIVE_COMPRESSION
    entry.external_attr = ARCHIVE_FILE_MODE
    entry.create_system = ARCHIVE_CREATE_SYSTEM
    return entry


def build_packages(root, output):
    root, output = Path(root).resolve(), Path(output).resolve()
    errors = validate(root)
    if errors:
        raise ValueError("Invalid source packages:\n" + "\n".join(errors))
    # The output directory may hold other files: the build writes only its own archives and
    # SHA256SUMS there, and an output that contains the source tree is refused outright.
    if root.is_relative_to(output):
        raise ValueError("Output must not be the repository root or one of its parents")
    if output.exists() and not output.is_dir():
        raise ValueError(f"Output exists and is not a directory: {output}")
    # Check every package BEFORE writing anything: a failing later package must not leave
    # a partially written output directory behind (docs/validation.md promises that).
    packages = []
    for entry in skill_entrypoints(root):
        package = entry.parent
        if output.is_relative_to(package):
            raise ValueError("Output must be outside skill directories")
        if package.is_symlink():
            raise ValueError(f"{package.name}: skill package directory is a symlink")
        # Hidden files and directories are editor and tooling artifacts: the validator
        # ignores them, so the archive must not ship them either. Sorting compares the POSIX
        # path text: comparing Path objects is case-insensitive on Windows, where `agents/`
        # would then sort before `LICENSE` and change the member order.
        files = sorted(
            (
                path
                for path in package.rglob("*")
                if path.is_file()
                and not hidden_segment(path.relative_to(root))
                # Interpreter caches written by running a skill script are not sources.
                and not tooling_artifact(path.relative_to(root).as_posix())
            ),
            key=lambda path: path.relative_to(root).as_posix(),
        )
        if any(
            path.is_symlink() and not hidden_segment(path.relative_to(root))
            for path in package.rglob("*")
        ):
            raise ValueError(f"{package.name}: distribution must not contain symlinks")
        packages.append((package, files))
    with tempfile.TemporaryDirectory(prefix="skill-distribution-output-") as build_temp:
        archives = []
        checksums = []
        for package, files in packages:
            archive_path = Path(build_temp) / f"{package.name}.zip"
            with zipfile.ZipFile(archive_path, "w", compression=ARCHIVE_COMPRESSION) as archive:
                for path in files:
                    name = path.relative_to(root).as_posix()
                    archive.writestr(archive_entry(name), path.read_bytes())
            with tempfile.TemporaryDirectory(prefix="skill-distribution-") as task_temp:
                extracted = Path(task_temp)
                with zipfile.ZipFile(archive_path) as archive:
                    archive.extractall(extracted)
                    for path in files:
                        if (extracted / path.relative_to(root)).read_bytes() != path.read_bytes():
                            raise ValueError(f"{package.name}: archive changed file contents")
                errors = validate(extracted)
                if errors:
                    raise ValueError("Invalid standalone archive:\n" + "\n".join(errors))
            archives.append(archive_path)
            checksums.append(
                f"{hashlib.sha256(archive_path.read_bytes()).hexdigest()}  {archive_path.name}"
            )
        # `newline="\n"` keeps the manifest byte-identical off Windows: `sha256sum -c` treats
        # a carriage return as part of the file name and reports every entry as missing.
        (Path(build_temp) / "SHA256SUMS").write_text(
            "\n".join(checksums) + "\n", encoding="utf-8", newline="\n"
        )
        # Everything succeeded: publish the archives, then the manifest that lists them.
        # Each file is copied next to its target and renamed over it, so a reader sees
        # either the old file or the new one; nothing else in the directory is touched.
        output.mkdir(parents=True, exist_ok=True)
        for staged in [*archives, Path(build_temp) / "SHA256SUMS"]:
            target = output / staged.name
            partial = output / f".{staged.name}.{os.urandom(8).hex()}.partial"
            # O_EXCL never opens an existing entry, so no symlink or unrelated file is written
            # through; 0o666 keeps the umask-derived mode a plain copy would get. O_BINARY
            # stops the Windows C runtime from rewriting newlines in the archive bytes.
            flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
            descriptor = os.open(partial, flags, 0o666)
            try:
                with os.fdopen(descriptor, "wb") as out, open(staged, "rb") as source:
                    shutil.copyfileobj(source, out)
                os.replace(partial, target)
            except BaseException:
                partial.unlink(missing_ok=True)
                raise
    return [output / archive.name for archive in archives]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--output-dir", type=Path, default=Path("dist"))
    args = parser.parse_args()
    for archive in build_packages(args.root, args.output_dir):
        print(f"PASS: standalone archive {archive.name}")


if __name__ == "__main__":
    main()
