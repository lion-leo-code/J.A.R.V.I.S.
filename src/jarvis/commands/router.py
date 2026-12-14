"""the offline command router. no model, no network: a short, fixed set of phrasings maps to
hardware tools. anything that does not match exactly returns None and goes to the ai instead,
so "turn the volume up" is instant and free, while "why is the sky blue" is a question for a model.

matching is deliberately strict (whole sentence, known verbs) so that ordinary conversation such
as "play me something about volume" is never mistaken for a command.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

POLITE = re.compile(r"^(?:(?:hey |hi |ok |okay )?jarvis[ ,]+)?(?:(?:can|could|would) you |please |pls |kindly )*")
TAIL = re.compile(r"(?: for me| please| pls| now| thanks| thank you)+$")
NUMBER = r"(\d{1,3})\s*(?:%|percent)?"

APP_STOP_WORDS = ("the ", "my ", "app ", "application ", "program ")


@dataclass(frozen=True)
class Intent:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    label: str = ""  # what the user asked for, in plain words (for logs and the audit trail)


def normalise(text: str) -> str:
    t = text.strip().lower()
    t = re.sub(r"[!?.,;:]+", " ", t)
    t = t.replace("wi-fi", "wifi").replace("wi fi", "wifi").replace("blue tooth", "bluetooth")
    t = re.sub(r"\s+", " ", t).strip()
    t = POLITE.sub("", t)
    t = TAIL.sub("", t)
    return t.strip()


def _clean_app(name: str) -> str:
    name = name.strip()
    changed = True
    while changed:
        changed = False
        for word in APP_STOP_WORDS:
            if name.startswith(word):
                name = name[len(word):].strip()
                changed = True
    for suffix in (" app", " application", " program"):
        if name.endswith(suffix):
            name = name[: -len(suffix)].strip()
    return name


def _level(kind: str, up: bool, amount: str | None) -> Intent:
    step = int(amount) if amount else 10
    step = max(1, min(100, step))
    return Intent(f"{kind}_change", {"delta": step if up else -step}, f"{kind} {'up' if up else 'down'} {step}")


def _on_off(word: str) -> bool:
    return word in ("on", "enable", "enabled", "start")


class CommandRouter:
    """call `match(text)`. returns an Intent or None."""

    def match(self, text: str) -> Intent | None:
        t = normalise(text)
        if not t or len(t) > 80:
            return None
        for rule in (self._volume, self._brightness, self._radio, self._media, self._screenshot, self._camera, self._battery,
                     self._apps):
            intent = rule(t)
            if intent is not None:
                return intent
        return None

    # -- volume and brightness -----------------------------------------------------------

    def _volume(self, t: str) -> Intent | None:
        if t in ("mute", "mute volume", "mute sound", "mute audio", "mute the volume", "mute the sound"):
            return Intent("volume_mute", {"muted": True}, "mute")
        if t in ("unmute", "unmute volume", "unmute sound", "unmute audio", "unmute the volume", "unmute the sound"):
            return Intent("volume_mute", {"muted": False}, "unmute")
        if t in ("louder", "turn it up", "volume louder"):
            return _level("volume", True, None)
        if t in ("quieter", "softer", "turn it down", "volume quieter"):
            return _level("volume", False, None)
        if t in ("max volume", "full volume", "volume max", "volume full"):
            return Intent("volume_set", {"level": 100}, "volume 100")
        if t in ("what is the volume", "whats the volume", "what's the volume", "volume level", "volume status",
                 "how loud is it", "get volume", "show volume"):
            return Intent("volume_get", {}, "volume level")
        m = re.fullmatch(rf"(?:set |change |put )?(?:the )?(?:volume|sound|audio)(?: level)?(?: to| at)? {NUMBER}", t)
        if m:
            return Intent("volume_set", {"level": min(100, int(m.group(1)))}, f"volume {m.group(1)}")
        m = re.fullmatch(rf"(?:turn |bring |put )?(?:the )?(?:volume|sound|audio)(?: level)? (up|down)(?: by {NUMBER})?", t)
        if m:
            return _level("volume", m.group(1) == "up", m.group(2))
        m = re.fullmatch(rf"(?:turn |bring |put )?(up|down|raise|lower|increase|decrease|reduce) the (?:volume|sound)(?: by {NUMBER})?", t)
        if m:
            return _level("volume", m.group(1) in ("up", "raise", "increase"), m.group(2))
        m = re.fullmatch(rf"(raise|lower|increase|decrease|reduce) (?:the )?(?:volume|sound)(?: by {NUMBER})?", t)
        if m:
            return _level("volume", m.group(1) in ("raise", "increase"), m.group(2))
        return None

    def _brightness(self, t: str) -> Intent | None:
        if t in ("dim", "dim the screen", "dim screen", "dimmer"):
            return _level("brightness", False, None)
        if t in ("brighten", "brighten the screen", "brighten screen", "brighter"):
            return _level("brightness", True, None)
        if t in ("max brightness", "full brightness", "brightness max", "brightness full"):
            return Intent("brightness_set", {"level": 100}, "brightness 100")
        if t in ("what is the brightness", "whats the brightness", "what's the brightness", "brightness level",
                 "get brightness", "show brightness"):
            return Intent("brightness_get", {}, "brightness level")
        m = re.fullmatch(rf"(?:set |change |put )?(?:the )?(?:screen )?brightness(?: level)?(?: to| at)? {NUMBER}", t)
        if m:
            return Intent("brightness_set", {"level": min(100, int(m.group(1)))}, f"brightness {m.group(1)}")
        m = re.fullmatch(rf"(?:turn |bring |put )?(?:the )?(?:screen )?brightness (up|down)(?: by {NUMBER})?", t)
        if m:
            return _level("brightness", m.group(1) == "up", m.group(2))
        m = re.fullmatch(rf"(?:turn |bring |put )?(up|down|raise|lower|increase|decrease|reduce) the (?:screen )?brightness(?: by {NUMBER})?", t)
        if m:
            return _level("brightness", m.group(1) in ("up", "raise", "increase"), m.group(2))
        m = re.fullmatch(rf"(raise|lower|increase|decrease|reduce) (?:the )?(?:screen )?brightness(?: by {NUMBER})?", t)
        if m:
            return _level("brightness", m.group(1) in ("raise", "increase"), m.group(2))
        return None

    # -- wifi and bluetooth ----------------------------------------------------------------

    def _radio(self, t: str) -> Intent | None:
        for radio in ("wifi", "bluetooth"):
            m = re.fullmatch(rf"(?:turn |switch )?(on|off) (?:the )?{radio}", t)
            if m:
                return Intent("radio_set", {"radio": radio, "on": m.group(1) == "on"}, f"{radio} {m.group(1)}")
            m = re.fullmatch(rf"(?:turn |switch )?{radio} (on|off)", t)
            if m:
                return Intent("radio_set", {"radio": radio, "on": m.group(1) == "on"}, f"{radio} {m.group(1)}")
            m = re.fullmatch(rf"(enable|disable|start|stop) (?:the )?{radio}", t)
            if m:
                return Intent("radio_set", {"radio": radio, "on": m.group(1) in ("enable", "start")},
                              f"{radio} {m.group(1)}")
            if t in (f"{radio} status", f"is {radio} on", f"is {radio} enabled", f"is the {radio} on"):
                return Intent("radio_get", {"radio": radio}, f"{radio} status")
        return None

    # -- media ---------------------------------------------------------------------------------

    def _media(self, t: str) -> Intent | None:
        if t in ("play", "pause", "play pause", "play/pause", "resume", "play music", "pause music", "resume music",
                 "play the music", "pause the music", "pause the song", "pause song", "pause the video",
                 "pause video", "resume video", "resume the video", "resume playback", "pause playback",
                 "toggle music", "toggle playback"):
            return Intent("media_key", {"key": "play_pause"}, "play or pause")
        if t in ("next", "next track", "next song", "skip", "skip song", "skip track", "skip this song",
                 "next video", "play next", "play the next song"):
            return Intent("media_key", {"key": "next"}, "next track")
        if t in ("previous", "previous track", "previous song", "prev", "prev track", "last song", "last track",
                 "go back", "play previous", "play the previous song"):
            return Intent("media_key", {"key": "previous"}, "previous track")
        if t in ("stop music", "stop the music", "stop playback", "stop media"):
            return Intent("media_key", {"key": "stop"}, "stop media")
        return None

    # -- screenshot, battery ---------------------------------------------------------------------

    def _screenshot(self, t: str) -> Intent | None:
        if re.fullmatch(r"(?:take |capture |grab |make )?(?:a |the |my )?(?:screenshot|screen shot|screen capture|"
                        r"screengrab)(?: of (?:the |my )?screen)?", t) or t in ("capture screen", "capture the screen",
                                                                          "take a picture of the screen",
                                                                          "screenshot please", "snap the screen"):
            return Intent("screenshot", {}, "screenshot")
        return None

    def _camera(self, t: str) -> Intent | None:
        if re.fullmatch(r"(?:take|snap|capture|click|shoot|grab|make)(?: me)?(?: a| another| one)? "
                        r"(?:photo|picture|pic|selfie|photograph)(?: of me| of myself)?"
                        r"(?: with| using| from)?(?: the| my)?(?: camera| webcam| front camera)?", t) \
                or t in ("selfie", "photo", "take a selfie", "camera", "open camera and take a photo"):
            return Intent("camera_photo", {}, "photo")
        return None

    def _battery(self, t: str) -> Intent | None:
        if t in ("battery", "battery level", "battery status", "battery percentage", "battery percent",
                 "check battery", "check the battery", "check battery level", "how much battery",
                 "how much battery is left", "how much battery do i have", "how much battery do i have left",
                 "what is the battery", "whats the battery", "what's the battery", "am i charging", "is it charging",
                 "is my laptop charging", "is the laptop charging", "show battery", "get battery",
                 "what is my battery level", "whats my battery level", "what's my battery level",
                 "what is the battery level", "what's the battery level", "battery left"):
            return Intent("battery", {}, "battery")
        return None

    # -- apps --------------------------------------------------------------------------------------

    def _apps(self, t: str) -> Intent | None:
        m = re.fullmatch(r"(?:open|launch|start|run) (.{1,40})", t)
        if m:
            name = _clean_app(m.group(1))
            if name and not _looks_conversational(name):
                return Intent("open_app", {"name": name}, f"open {name}")
        m = re.fullmatch(r"(?:close|quit|exit|kill|terminate) (.{1,40})", t)
        if m:
            name = _clean_app(m.group(1))
            if name and not _looks_conversational(name):
                return Intent("close_app", {"name": name}, f"close {name}")
        return None


def _looks_conversational(name: str) -> bool:
    """"open a discussion about taxes" is not an app. app names are short, with no question words."""
    words = name.split()
    if len(words) > 3:
        return True
    return bool(set(words) & {"a", "an", "about", "why", "how", "what", "if", "that", "this", "up", "and", "to"})
