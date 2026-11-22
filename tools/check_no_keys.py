#!/usr/bin/env python3
"""Fail if a secret ended up inside the APK.

The release page is public, so an APK is a public file. This scans the packaged
Python and the archive itself for the shapes of the keys this app uses, and exits
non-zero if it finds one.

Usage: python3 tools/check_no_keys.py bin/shack-*.apk
"""

from __future__ import annotations

import io
import re
import sys
import tarfile
import zipfile
from pathlib import Path

# Key shapes: Groq keys, Fish Audio keys, and the generic bearer form.
PATTERNS = (
    re.compile(rb"gsk_[A-Za-z0-9]{20,}"),
    re.compile(rb"sk-fish-[A-Za-z0-9_\-]{12,}"),
    re.compile(rb"sk-[A-Za-z0-9]{32,}"),
)


def scan(blob: bytes, where: str) -> list[str]:
    hits = []
    for pattern in PATTERNS:
        for match in pattern.finditer(blob):
            preview = match.group(0)[:12].decode("ascii", "replace")
            hits.append(f"{where}: {preview}...")
    return hits


def main() -> int:
    if len(sys.argv) < 2:
        print("usage: check_no_keys.py <apk>")
        return 2
    apk = Path(sys.argv[1])
    if not apk.exists():
        print(f"no such file: {apk}")
        return 2

    hits: list[str] = []
    with zipfile.ZipFile(apk) as archive:
        for name in archive.namelist():
            if name.endswith((".pyc", ".py", ".json", ".txt", ".env")):
                hits += scan(archive.read(name), name)
            if name.endswith("private.tar"):
                with tarfile.open(fileobj=io.BytesIO(archive.read(name))) as tar:
                    for member in tar.getmembers():
                        if member.isfile() and member.name.endswith((".pyc", ".py")):
                            handle = tar.extractfile(member)
                            if handle is not None:
                                hits += scan(handle.read(), member.name)
        hits += scan(apk.read_bytes(), apk.name)

    if hits:
        print("FOUND SECRETS IN THE BUILD:")
        for hit in sorted(set(hits)):
            print("  " + hit)
        return 1
    print(f"RESULT clean: no keys inside {apk.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
