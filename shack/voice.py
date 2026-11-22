"""Voice in and voice out.

Out, best first: Android's own TextToSpeech with a hand picked neural voice
(inside the APK), termux-tts-speak on Termux, plyer as a safety net, then
espeak / spd-say / say on a desktop. Printing to the terminal is the floor.

In: Android's recogniser, termux-speech-to-text, or a recording transcribed by
Whisper.

The voice itself comes from `voices.py` - a profile with a pitch, a rate and a
shortlist of voice names. The default is a warm, soft, youthful female modelled
on Rumi from KPop Demon Hunters.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from . import ui, voices
from .voices import VoiceProfile

_EMOJI = re.compile(
    "[" "\U0001f300-\U0001faff" "\U00002600-\U000027bf" "\U0001f1e6-\U0001f1ff" "]+",
    flags=re.UNICODE,
)
_MARKDOWN = re.compile(r"[*_`#>~|]+")
_SENTENCE = re.compile(r"(?<=[.!?])\s+")


def _plyer(module: str):
    """Import a plyer facade on Android, or return None on any other system."""
    try:
        import importlib

        return importlib.import_module(f"plyer.{module}")
    except Exception:  # noqa: BLE001 - plyer is optional and Android only
        return None


def _which(*names: str) -> str | None:
    for name in names:
        path = shutil.which(name)
        if path:
            return path
    return None


def clean_for_speech(text: str) -> str:
    """Strip anything a voice shouldn't read out loud."""
    text = re.sub(r"```.*?```", " ", text, flags=re.S)
    text = _MARKDOWN.sub(" ", text)
    text = _EMOJI.sub(" ", text)
    text = text.replace("—", ",").replace("–", ",").replace(" ;", ",")
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    text = re.sub(r"\(\s*\)|\[\s*\]", " ", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def pace(text: str) -> list[str]:
    """Break speech into sentences so the delivery has real pauses."""
    parts = [p.strip() for p in _SENTENCE.split(text) if p.strip()]
    return parts or ([text.strip()] if text.strip() else [])


class Voice:
    def __init__(
        self,
        enabled: bool = True,
        rate: int = 0,
        profile: str | VoiceProfile | None = None,
        fish_key: str = "",
        fish_voice: str = "",
        fish_model: str = "s2.1-pro-free",
        cache_dir=None,
    ) -> None:
        self.enabled = enabled
        self.rate = rate
        self.fish_key = (fish_key or "").strip()
        self.fish_voice = (fish_voice or "").strip()
        self.fish_model = (fish_model or "s2.1-pro-free").strip()
        self._cache_dir = cache_dir
        self.last_error = ""
        self.fish_error = ""
        self.profile: VoiceProfile = (
            profile if isinstance(profile, VoiceProfile) else voices.get(profile)
        )

        self._android = None
        self._android_tts = None
        self._http = None
        self._fish = None
        self.android_error = ""
        self.speaker: tuple[str, str] | None = None

        # Fish Audio first: a real voice, not a phone engine reading syllables.
        self._fish = self._make_fish()
        if self._fish is not None:
            self.speaker = ("fish", "fish")

        self._android = self._make_android()
        healthy = self._android is not None and getattr(self._android, "ok", False)
        if self.speaker is not None:
            pass
        elif healthy:
            self.speaker = ("android", "android")
        else:
            self.speaker = self._detect_speaker()
            if self.speaker is None and self._inside_android():
                # plyer talks to the very engine that just refused to start, so the
                # online voice goes first when the phone is the problem.
                self._http = self._make_http()
                if self._http is not None:
                    self.speaker = ("http", "online")
            if self.speaker is None:
                facade = _plyer("tts")
                if facade is not None:
                    self._android_tts = facade
                    self.speaker = ("plyer-tts", "plyer")

        self._android_stt = _plyer("stt")
        self.stt = _which("termux-speech-to-text")
        self.recorder = _which("termux-microphone-record")

    # ------------------------------------------------------------------ setup
    def _make_android(self):
        """Native Android TTS, only inside a real APK build."""
        try:
            from . import tts_android
        except Exception:  # noqa: BLE001
            return None
        speaker = tts_android.make(self.profile)
        if speaker is None or not getattr(speaker, "ok", False):
            self.android_error = tts_android.last_error()
        return speaker

    def _make_http(self):
        """The online voice, for phones whose own engine refuses to speak."""
        try:
            from . import tts_http
        except Exception:  # noqa: BLE001
            return None
        return tts_http.make(self.config_dir() / "cache")

    @staticmethod
    def _inside_android() -> bool:
        if any(key.startswith("ANDROID_") for key in os.environ):
            return True
        try:
            import importlib.util

            return importlib.util.find_spec("jnius") is not None
        except Exception:  # noqa: BLE001
            return False

    def _make_fish(self):
        """Fish Audio, when this build or this phone has a key for it."""
        if not self.fish_key:
            return None
        try:
            from . import tts_fish
        except Exception:  # noqa: BLE001
            return None
        cache = Path(self._cache_dir or os.path.join(tempfile.gettempdir(), "shack-voice"))
        speaker = tts_fish.make(
            cache, self.fish_key, self.fish_voice, self.fish_model, speed=self.profile.rate
        )
        if speaker is None:
            self.fish_error = getattr(speaker, "last_error", "") or "Fish Audio would not start"
        return speaker

    @staticmethod
    def _detect_speaker() -> tuple[str, str] | None:
        for name in ("termux-tts-speak", "espeak-ng", "espeak", "spd-say", "say"):
            path = _which(name)
            if path:
                return (name, path)
        return None

    @property
    def can_speak(self) -> bool:
        return self.speaker is not None

    @property
    def can_listen(self) -> bool:
        return self.stt is not None or self.recorder is not None or self._android_stt is not None

    listen_error = ""

    def self_test(self) -> list[tuple[str, bool, str]]:
        """Try every route out loud and report which ones actually produce sound."""
        results: list[tuple[str, bool, str]] = []
        line = "Hi, it is me. This is how I sound."
        if self._fish is not None:
            ok = bool(self._fish.say(line))
            results.append(("Fish Audio", ok, "" if ok else (self._fish.last_error or "no audio")))
        elif not self.fish_key:
            results.append(("Fish Audio", False, "no key, add one with /voicekey"))
        if self._android is not None:
            if getattr(self._android, "ok", False):
                ok = bool(self._android.prove_audio())
                results.append(("device voice", ok, "" if ok else (self._android.last_error or "no sound")))
            else:
                results.append(("device voice", False, self.android_error or "engine would not start"))
        speaker = self._http or self._make_http()
        if speaker is not None:
            self._http = speaker
            ok = bool(speaker.say(line))
            results.append(("online voice", ok, "" if ok else (speaker.last_error or "no audio")))
        else:
            results.append(("online voice", False, "no audio player in this build"))
        for name in ("termux-tts-speak", "espeak-ng", "espeak"):
            path = _which(name)
            if path:
                ok = self._run(path, name, line)
                results.append((name, ok, "" if ok else "command failed"))
        return results

    def config_dir(self):
        from .config import Config

        return Config.load().data_dir

    def describe(self) -> str:
        where = {
            "fish": "Fish Audio",
            "android": "Android",
            "termux-tts-speak": "Termux",
            "plyer-tts": "plyer",
            "http": "online voice",
        }.get(self.speaker[0] if self.speaker else "", self.speaker[0] if self.speaker else "silent")
        line = f"{self.profile.label} · {self.profile.blurb} · {where}"
        if self.android_error and where != "Android":
            line += f" (device engine: {self.android_error[:90]})"
        if getattr(self._android, "voice_name", ""):
            line += f" · {self._android.voice_name}"
        return line

    def set_profile(self, key: str) -> str:
        """Switch voice live, keeping whatever engine is already running."""
        profile = voices.get(key)
        self.profile = profile
        if self._android is not None:
            self._android.apply(profile)
        return f"Voice set to {profile.label}: {profile.blurb}."

    # ----------------------------------------------------------------- speak
    def say(self, text: str) -> None:
        text = clean_for_speech(text)
        if not text:
            return
        ui.shack(text)
        if not (self.enabled and self.speaker):
            return
        name, path = self.speaker

        if name == "fish":
            if self._fish is not None and self._fish.say(text):
                return
            # Fish refused or the network dropped: use the best route left
            self.last_error = getattr(self._fish, "last_error", "") if self._fish else ""
            for fallback in ("android", "http"):
                if fallback == "android" and getattr(self._android, "ok", False):
                    if self._android.say(text):
                        return
                if fallback == "http" and self._http is not None and self._http.say(text):
                    return
            return

        if name == "android":
            if self._android.say(text):
                return
            self.android_error = getattr(self._android, "last_error", "") or "it produced no sound"
            self._http = self._http or self._make_http()
            if self._http is not None and self._http.say(text):
                self.speaker = ("http", "online")
                self._http_failures = 0
            return

        if name == "http":
            if self._http is not None and self._http.say(text):
                self._http_failures = 0
                return
            self._http_failures = getattr(self, "_http_failures", 0) + 1
            if self._http_failures >= 3:
                # three sentences in a row with no audio: stop pretending, but keep the
                # route so the next message can try again once the connection is back
                self.speaker = ("http", "online")
            return

        if name == "plyer-tts":
            for chunk in pace(text):
                try:
                    self._android_tts.speak(chunk)
                    time.sleep(0.15)
                except Exception:  # noqa: BLE001 - device TTS can refuse
                    self.speaker = None
                    return
            return

        for sentence in pace(text):
            if not self._run(path, name, sentence):
                self._http = self._http or self._make_http()
                if self._http is not None and self._http.say(text):
                    self.speaker = ("http", "online")
                else:
                    self.speaker = (name, path)
                return
            time.sleep(0.08 if name != "termux-tts-speak" else 0.0)

    def _run(self, path: str, name: str, sentence: str) -> bool:
        """Speak one sentence, stepping down to simpler flags if rejected."""
        for cmd in self._commands(path, name, sentence):
            try:
                result = subprocess.run(
                    cmd,
                    check=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=120,
                )
            except (OSError, subprocess.SubprocessError):
                return False
            if result.returncode == 0:
                return True
        return False

    def _commands(self, path: str, name: str, sentence: str) -> list[list[str]]:
        """Full flag set first, then progressively plainer attempts."""
        profile = self.profile
        pitch = profile.pitch
        rate = profile.rate

        if name == "termux-tts-speak":
            full = [path]
            if profile.termux_engine:
                full += ["-e", profile.termux_engine]
            full += ["-p", f"{pitch:.2f}", "-r", f"{rate:.2f}", sentence]
            plain = [path, sentence]
            return [full, [path, "-p", f"{pitch:.2f}", sentence], plain]

        if name == "espeak-ng" or name == "espeak":
            speed = str(max(80, min(300, int(175 * rate))))
            level = str(max(0, min(99, int(50 * pitch))))
            return [
                [path, "-v", profile.espeak_voice, "-s", speed, "-p", level, sentence],
                [path, "-s", speed, sentence],
                [path, sentence],
            ]

        if name == "spd-say":
            speed = str(int((rate - 1.0) * 100))
            level = str(int((pitch - 1.0) * 100))
            return [
                [path, "-w", "-r", speed, "-p", level, sentence],
                [path, "-w", sentence],
            ]

        if name == "say":
            speed = str(max(120, min(300, int(180 * rate))))
            return [[path, "-r", speed, sentence], [path, sentence]]

        return [[path, sentence]]

    def beep(self) -> None:
        """Short cue used when a wake word is heard."""
        if sys.stdout.isatty():
            print("\a", end="", flush=True)

    def stop(self) -> None:
        if self._android is not None:
            self._android.stop()
        if self._http is not None:
            self._http.stop()

    # ---------------------------------------------------------------- listen
    def listen(self, prompt_label: str = "you") -> str:
        """One turn of user input, by voice when possible, else typed."""
        if self._android_stt is not None and not self.stt:
            heard = self._listen_android()
            if heard:
                print(f"{ui.you_prompt()}{heard}")
                return heard
        if self.stt:
            ui.info("listening…")
            try:
                out = subprocess.run(
                    [self.stt],
                    capture_output=True,
                    text=True,
                    timeout=30,
                )
                text = (out.stdout or "").strip()
                if text:
                    print(f"{ui.you_prompt()}{text}")
                    return text
                ui.warn("nothing heard, type instead")
            except (OSError, subprocess.SubprocessError):
                ui.warn("speech recognition failed, type instead")
        try:
            return input(ui.you_prompt()).strip()
        except EOFError:
            return ""

    def mic_permission(self) -> str:
        """Ask for the microphone once, and say plainly if it is refused."""
        try:
            from android.permissions import Permission, check_permission, request_permissions
        except Exception:  # noqa: BLE001 - not Android, or no permission module
            return "unknown"
        try:
            if check_permission(Permission.RECORD_AUDIO):
                return "granted"
            request_permissions([Permission.RECORD_AUDIO])
            deadline = time.time() + 8
            while time.time() < deadline:
                if check_permission(Permission.RECORD_AUDIO):
                    return "granted"
                time.sleep(0.3)
            return "denied"
        except Exception as exc:  # noqa: BLE001
            return f"error ({exc.__class__.__name__})"

    def _listen_android(self, seconds: int = 10) -> str:
        """One shot of Android's own recogniser.

        Two things matter here. The recogniser returns up to a thousand candidate
        sentences, so only the best one is used; joining them all used to send
        nonsense to the model. And it defaults to offline recognition, which
        silently fails when the offline language pack was never downloaded, so we
        ask for the online recogniser instead.
        """
        self.listen_error = ""
        stt = self._android_stt
        if stt is None:
            self.listen_error = "this phone has no speech recogniser"
            return ""
        permission = self.mic_permission()
        if permission == "denied":
            self.listen_error = (
                "the microphone is blocked. Open Settings, Apps, SHACK, Permissions, "
                "and allow Microphone, then try the mic again"
            )
            return ""
        try:
            stt.errors = []
            stt.results = []
            stt.partial_results = []
            stt.prefer_offline = False
            stt.language = "en-US"
            stt.start()
            deadline = time.time() + seconds
            while time.time() < deadline:
                time.sleep(0.25)
                if not getattr(stt, "listening", False):
                    break
            else:
                stt.stop()

            results = [str(r).strip() for r in (getattr(stt, "results", None) or []) if str(r).strip()]
            errors = [str(e) for e in (getattr(stt, "errors", None) or [])]
            try:
                stt.stop()
            except Exception:  # noqa: BLE001
                pass
            if results:
                return results[0]
            if errors:
                self.listen_error = self._mic_error(errors[-1])
            else:
                self.listen_error = "no speech reached the recogniser"
            return ""
        except Exception as exc:  # noqa: BLE001 - recogniser missing or denied
            self.listen_error = f"the recogniser failed ({exc.__class__.__name__})"
            return ""

    @staticmethod
    def _mic_error(raw: str) -> str:
        """Turn Google's error codes into something a person can act on."""
        table = {
            "insufficient_permissions": "the microphone is blocked. Allow Microphone in Settings, Apps, SHACK",
            "network": "speech recognition needs a data connection and there is none",
            "network_timeout": "speech recognition timed out on the network. Try again on wifi",
            "audio": "the phone could not open the microphone. Something else may be using it",
            "recognizer_busy": "the recogniser was busy. Wait a second and try again",
            "no_match": "I heard something but could not make out words",
            "speech_timeout": "I did not hear any speech. Tap Mic and speak right away",
            "server": "Google's recognition server refused. Try again on wifi",
            "client": "the recogniser was interrupted",
        }
        code = raw.split("error:")[-1].strip() if "error:" in raw else raw.strip()
        return table.get(code, f"speech recognition failed ({code})")

    def record_and_transcribe(self, brain, seconds: int = 6) -> str:
        """Record a clip with termux-microphone-record and transcribe it."""
        if not self.recorder:
            ui.warn("termux-microphone-record not found (pkg install termux-api)")
            return ""
        tmp = Path(tempfile.mkdtemp()) / "clip.m4a"
        try:
            subprocess.run(
                [self.recorder, "-f", str(tmp), "-l", str(seconds)],
                check=False,
                timeout=seconds + 10,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            time.sleep(0.4)
            if not tmp.exists() or tmp.stat().st_size < 512:
                ui.warn("no audio captured")
                return ""
            return brain.transcribe(tmp)
        except (OSError, subprocess.SubprocessError) as exc:
            ui.warn(f"recording failed: {exc.__class__.__name__}")
            return ""
        finally:
            try:
                subprocess.run(
                    [self.recorder, "-q"],
                    check=False,
                    timeout=10,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                )
            except (OSError, subprocess.SubprocessError):
                pass
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass


def _chunks(text: str, size: int) -> list[str]:
    if len(text) <= size:
        return [text]
    parts: list[str] = []
    for sentence in _SENTENCE.split(text):
        if not parts or len(parts[-1]) + len(sentence) + 1 > size:
            parts.append(sentence)
        else:
            parts[-1] += " " + sentence
    return [p for p in (part.strip() for part in parts) if p]


def mute() -> None:
    os.environ["SHACK_MUTED"] = "1"
