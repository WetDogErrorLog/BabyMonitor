"""
Music playback for Mother Duck.

MixerPlayer plays a single audio track (or list of tracks) through write_playback(),
optionally looping. Used exclusively by music_player.

Soundscape playback is handled by soundscape_engine.SoundscapeEngine.
"""

import logging
import os
import subprocess
import threading

from audio import amp_disable, amp_enable, mix_pcm, write_playback
from config import AUDIO_CHUNK, AUDIO_EXTENSIONS, AUDIO_RATE, MUSIC_DIR

logger = logging.getLogger(__name__)


# ── Music track scanning ───────────────────────────────────────────────────

def scan_music() -> list[dict]:
    """Recursively list all audio files under MUSIC_DIR."""
    tracks = []
    if not os.path.isdir(MUSIC_DIR):
        logger.warning(f"MUSIC_DIR not found: {MUSIC_DIR}")
        return tracks
    for root, _, files in os.walk(MUSIC_DIR):
        for f in sorted(files):
            if os.path.splitext(f)[1].lower() in AUDIO_EXTENSIONS:
                rel = os.path.relpath(os.path.join(root, f), MUSIC_DIR)
                tracks.append({"path": rel, "name": os.path.splitext(f)[0]})
    tracks.sort(key=lambda t: t["path"].lower())
    return tracks


# ── MixerPlayer ────────────────────────────────────────────────────────────

class MixerPlayer:
    """Plays one or more audio tracks through write_playback(), optionally looping."""

    def __init__(self):
        self._stop      = threading.Event()
        self._stop.set()
        self._tracks: list[tuple[str, float]] = []  # [(abs_path, volume)]
        self._loop      = False
        self._thread: threading.Thread | None = None
        self._lock      = threading.Lock()
        self._vol_scale = [0.8]  # mutable — thread reads this live

    def start(self, tracks: list[tuple[str, float]], loop: bool):
        self._stop_and_join()
        with self._lock:
            self._tracks       = list(tracks)
            self._loop         = loop
            self._vol_scale[0] = tracks[0][1] if tracks else 0.8
            self._stop         = threading.Event()
        self._thread = threading.Thread(
            target=MixerPlayer._run,
            args=(list(tracks), loop, self._stop, self._vol_scale),
            daemon=True,
        )
        self._thread.start()
        logger.info(f"MixerPlayer started: {len(tracks)} track(s), loop={loop}")

    def set_volume(self, volume: float):
        """Update playback volume live without restarting the track."""
        self._vol_scale[0] = max(0.0, min(1.0, volume))

    def stop(self):
        self._stop_and_join()
        with self._lock:
            self._tracks = []

    def status(self) -> dict:
        with self._lock:
            playing = not self._stop.is_set() and bool(self._tracks)
            return {
                "playing": playing,
                "tracks":  [{"path": p, "volume": v} for p, v in self._tracks],
                "loop":    self._loop,
            }

    def _stop_and_join(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    @staticmethod
    def _open_proc(path: str) -> subprocess.Popen:
        return subprocess.Popen(
            ["sox", path, "-t", "raw", "-r", str(AUDIO_RATE),
             "-e", "signed", "-b", "32", "-c", "2", "-"],
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )

    @staticmethod
    def _run(tracks: list[tuple[str, float]], loop: bool, stop_ev: threading.Event,
             vol_scale: list):
        # Write silence to flush the I2S pipeline before enabling amp — prevents start pop
        silence = bytes(AUDIO_CHUNK * 8)
        for _ in range(4):
            write_playback(silence)
        amp_enable()
        try:
            chunk = AUDIO_CHUNK * 8
            while not stop_ev.is_set():
                procs = [MixerPlayer._open_proc(path) for path, _ in tracks]
                done  = [False] * len(procs)
                while not stop_ev.is_set():
                    bufs = []
                    for i, (proc, _) in enumerate(zip(procs, tracks)):
                        if done[i]:
                            continue
                        data = proc.stdout.read(chunk)
                        if data:
                            bufs.append((data, vol_scale[0]))
                        else:
                            done[i] = True
                            proc.wait()
                    if not bufs:
                        break
                    mixed = mix_pcm(bufs)
                    if mixed:
                        write_playback(mixed)
                for p in procs:
                    try:
                        p.kill()
                    except Exception:
                        pass
                if not loop:
                    break
        finally:
            amp_disable()
            logger.info("MixerPlayer thread finished")


# ── Singleton ──────────────────────────────────────────────────────────────

music_player = MixerPlayer()  # one track at a time, loop=False
