#!/usr/bin/env python3
"""Generate one line with Fish Audio, so a voice can be heard before shipping it.

Usage:
    FISH_KEY=sk-fish-... python3 tools/fish_say.py out.mp3 [voice_id] [text]
"""

from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

API = "https://api.fish.audio/v1/tts"


def main() -> int:
    key = (os.environ.get("FISH_KEY") or os.environ.get("FISH_AUDIO_API_KEY") or "").strip()
    if not key:
        print("set FISH_KEY first")
        return 2
    out = Path(sys.argv[1] if len(sys.argv) > 1 else "sample.mp3")
    voice = sys.argv[2] if len(sys.argv) > 2 else (os.environ.get("FISH_REFERENCE_ID") or "")
    text = (
        sys.argv[3]
        if len(sys.argv) > 3
        else "Good evening Afick. This is how I will sound from now on."
    )
    payload = {
        "text": text,
        "format": "mp3",
        "mp3_bitrate": 128,
        "chunk_length": 300,
        "normalize": True,
        "prosody": {"speed": 0.94, "volume": 0},
    }
    if voice:
        payload["reference_id"] = voice
    request = urllib.request.Request(
        API,
        data=json.dumps(payload).encode(),
        headers={
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
            "model": os.environ.get("FISH_MODEL", "s2.1-pro-free"),
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            audio = response.read()
    except urllib.error.HTTPError as exc:
        print(f"Fish refused it: HTTP {exc.code} {exc.read().decode('utf-8', 'replace')[:300]}")
        return 1
    except Exception as exc:  # noqa: BLE001
        print(f"could not reach Fish Audio: {type(exc).__name__} {exc}")
        return 1
    out.write_bytes(audio)
    print(f"RESULT wrote {out} ({len(audio)} bytes) with voice {voice or 'default'}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
