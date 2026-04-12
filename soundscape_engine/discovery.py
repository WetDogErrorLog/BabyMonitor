"""
Soundscape set discovery for mynoise.net–format audio sets.

Each set is a subdirectory containing channel pair files named:
  0a.ogg  0b.ogg  (channel 0)
  1a.ogg  1b.ogg  (channel 1)
  ...
  9a.ogg  9b.ogg  (channel 9)

Optional SVG icon lives alongside the directory (not inside it):
  ~/soundscapes/fin_whale/    ← set directory
  ~/soundscapes/fin_whale.svg ← icon
"""

import json
import os

_CHANNEL_COUNT = 10


def scan_sets(soundscape_dir: str) -> list[dict]:
    """Scan soundscape_dir for valid set subdirectories.
    Returns [{name, has_icon}] sorted by name."""
    sets = []
    if not os.path.isdir(soundscape_dir):
        return sets
    for entry in sorted(os.scandir(soundscape_dir), key=lambda e: e.name.lower()):
        if not entry.is_dir():
            continue
        if not _has_channel_files(entry.path):
            continue
        icon_path = os.path.join(soundscape_dir, entry.name + ".svg")
        sets.append({"name": entry.name, "has_icon": os.path.isfile(icon_path)})
    return sets


def load_set_channels(set_dir: str) -> list[tuple[str | None, str | None]]:
    """Return 10 channel pairs for a set directory.
    Each element is (a_path_or_None, b_path_or_None)."""
    channels = []
    for i in range(_CHANNEL_COUNT):
        a = os.path.join(set_dir, f"{i}a.ogg")
        b = os.path.join(set_dir, f"{i}b.ogg")
        channels.append((
            a if os.path.isfile(a) else None,
            b if os.path.isfile(b) else None,
        ))
    return channels


def load_channel_names(set_dir: str) -> list[str]:
    """Read per-channel names from channels.json, falling back to 'Ch N'."""
    names = [f"Ch {i}" for i in range(_CHANNEL_COUNT)]
    try:
        with open(os.path.join(set_dir, "channels.json")) as f:
            data = json.load(f)
        for i, name in data.get("channels", {}).items():
            idx = int(i)
            if 0 <= idx < _CHANNEL_COUNT:
                names[idx] = name
    except (FileNotFoundError, json.JSONDecodeError, ValueError):
        pass
    return names


def _has_channel_files(set_dir: str) -> bool:
    """Return True if the directory contains at least one valid channel file."""
    for i in range(_CHANNEL_COUNT):
        for suffix in ("a", "b"):
            if os.path.isfile(os.path.join(set_dir, f"{i}{suffix}.ogg")):
                return True
    return False
