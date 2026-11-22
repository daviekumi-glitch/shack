"""Her real voice, from Fish Audio.

The phone's own speech engine will not start for this app, and the public endpoint
that stood in for it sounds like a public endpoint. Fish Audio generates each
sentence as an MP3 in a cloned or library voice, so she sounds like a person.

Everything about the download, the cache and the playback is shared with the
fallback voice in tts_http; only the fetch changes.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path

from . import tts_http

ENDPOINT = "https://api.fish.audio/v1/tts"
DEFAULT_MODEL = "s2.1-pro-free"
_CHUNK = 500  # Fish handles long text well and keeps prosody steadier that way


class FishSpeaker(tts_http.HttpSpeaker):
    """Speaks through Fish Audio, played by the same audio path as the fallback."""

    def __init__(
        self,
        cache_dir: Path,
        api_key: str,
        reference_id: str = "",
        model: str = DEFAULT_MODEL,
        speed: float = 0.94,
    ) -> None:
        super().__init__(cache_dir, speed=speed)
        self.api_key = (api_key or "").strip()
        self.reference_id = (reference_id or "").strip()
        self.model = (model or DEFAULT_MODEL).strip()
        self.voice_name = f"Fish Audio {self.model}"
        if not self.api_key:
            self.ok = False
            self.last_error = "no Fish Audio key"
        elif self.ok:
            self.last_error = ""

    # ------------------------------------------------------------------ fetch
    def _fetch(self, sentence: str) -> Path | None:
        key = f"fish|{self.model}|{self.reference_id}|{self.speed}|{sentence}"
        target = self.cache / f"say_{tts_http._hash(key)}.mp3"  # noqa: SLF001
        if target.exists() and target.stat().st_size > 800:
            return target

        body = {
            "text": sentence,
            "format": "mp3",
            "mp3_bitrate": 128,
            "chunk_length": 300,
            "normalize": True,
            "prosody": {"speed": round(float(self.speed), 2)},
        }
        if self.reference_id:
            body["reference_id"] = self.reference_id
        request = urllib.request.Request(
            ENDPOINT,
            data=json.dumps(body).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "model": self.model,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=25) as response:
                audio = response.read()
        except urllib.error.HTTPError as exc:
            detail = ""
            try:
                detail = exc.read().decode("utf-8", "replace")[:120]
            except Exception:  # noqa: BLE001
                pass
            self.last_error = f"Fish Audio refused it ({exc.code}) {detail}".strip()
            return None
        except Exception as exc:  # noqa: BLE001
            self.last_error = f"Fish Audio could not be reached ({exc.__class__.__name__})"
            return None

        if len(audio) < 800:
            self.last_error = "Fish Audio returned no audio"
            return None
        try:
            target.write_bytes(audio)
        except OSError:
            return None
        return target

    def say(self, text: str) -> bool:
        if not self.ok:
            return False
        pieces = tts_http._split(text, _CHUNK)  # noqa: SLF001
        if not pieces:
            return True
        for piece in pieces:
            path = self._fetch(piece)
            if path is None:
                return False
            if self._play_media_player(path):
                continue
            if not self._play_kivy(path):
                return False
        return True


def make(cache_dir: Path, api_key: str, reference_id: str = "", model: str = DEFAULT_MODEL, speed: float = 0.94):
    """Return a working Fish speaker, or None when there is no key or no player."""
    try:
        speaker = FishSpeaker(cache_dir, api_key, reference_id, model, speed)
    except Exception:  # noqa: BLE001
        return None
    return speaker if speaker.ok else None
