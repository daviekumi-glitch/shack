#!/usr/bin/env python3
"""Clone a voice on Fish Audio from a short clip and print its model id.

Usage:
    FISH_KEY=sk-fish-... python3 tools/fish_clone.py clip.wav "Rumi"

The id it prints goes into the build as FISH_REFERENCE_ID, or straight into the
app's .env. Fish accepts wav and mp3; 10 to 30 seconds of clean speech is best.
"""

from __future__ import annotations

import json
import mimetypes
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

API = "https://api.fish.audio/model"


def _multipart(fields: dict[str, str], files: dict[str, Path]) -> tuple[bytes, str]:
    boundary = f"----shack{uuid.uuid4().hex}"
    body = bytearray()
    for name, value in fields.items():
        body += f"--{boundary}\r\n".encode()
        body += f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode()
        body += f"{value}\r\n".encode()
    for name, path in files.items():
        mime = mimetypes.guess_type(path.name)[0] or "audio/wav"
        body += f"--{boundary}\r\n".encode()
        body += (
            f'Content-Disposition: form-data; name="{name}"; filename="{path.name}"\r\n'
        ).encode()
        body += f"Content-Type: {mime}\r\n\r\n".encode()
        body += path.read_bytes() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()
    return bytes(body), f"multipart/form-data; boundary={boundary}"


def create(key: str, clip: Path, title: str) -> dict:
    body, content_type = _multipart(
        {"type": "tts", "title": title, "train_mode": "fast", "visibility": "private"},
        {"voices": clip},
    )
    request = urllib.request.Request(
        API,
        data=body,
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": content_type,
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=180) as response:
        return json.loads(response.read().decode("utf-8", "replace"))


def main() -> int:
    key = (os.environ.get("FISH_KEY") or os.environ.get("FISH_AUDIO_API_KEY") or "").strip()
    if not key:
        print("set FISH_KEY first, like FISH_KEY=sk-fish-... python3 tools/fish_clone.py clip.wav")
        return 2
    if len(sys.argv) < 2:
        print("usage: fish_clone.py <clip.wav> [title]")
        return 2
    clip = Path(sys.argv[1])
    if not clip.exists():
        print(f"no such file: {clip}")
        return 2
    title = sys.argv[2] if len(sys.argv) > 2 else "Rumi"
    try:
        result = create(key, clip, title)
    except urllib.error.HTTPError as exc:
        print(f"Fish refused it: HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:300]}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"could not reach Fish Audio: {type(exc).__name__} {exc}")
        return 1

    model_id = result.get("_id") or result.get("id") or ""
    print(f"RESULT model id: {model_id}")
    print(f"RESULT title: {result.get('title', title)}")
    if model_id:
        print(f"next: FISH_REFERENCE_ID={model_id} ./build.sh")
    return 0 if model_id else 1


if __name__ == "__main__":
    raise SystemExit(main())
