"""
SoundscapeEngine — plays one mynoise.net soundscape set at a time.

A set has up to 10 channels, each driven by a sox subprocess looping
its a/b ogg pair. A mixer thread reads PCM from all active channel
procs, applies per-channel volume, and writes the blended output to
the I2S speaker via audio.write_playback().

Volume changes take effect within the next PCM chunk (~64ms at 16 kHz)
without restarting any subprocess.
"""

import logging
import random
import subprocess
import threading
import time

from audio import amp_disable, amp_enable, mix_pcm, write_playback
from config import AUDIO_CHUNK, AUDIO_RATE
from soundscape_engine.discovery import load_channel_names, load_set_channels

logger = logging.getLogger(__name__)

NUM_CHANNELS = 10


class SoundscapeEngine:

    def __init__(self):
        self._stop          = threading.Event()
        self._stop.set()                         # idle at construction
        self._set_name: str | None = None
        self._set_dir:  str | None = None
        self._volumes       = [0.0] * NUM_CHANNELS    # modified in-place for live updates
        self._channel_names = [f"Ch {i}" for i in range(NUM_CHANNELS)]
        self._lock          = threading.Lock()
        self._thread: threading.Thread | None = None

    # ── Public API ────────────────────────────────────────────────────────

    def start(self, set_name: str, set_dir: str, volumes: list[float] | None = None):
        """Load a set and begin playback. Stops any current playback first."""
        self._stop_and_join()

        channels = load_set_channels(set_dir)
        active   = [(i, a, b) for i, (a, b) in enumerate(channels) if a or b]
        if not active:
            logger.warning(f"No channel files found in {set_dir}")
            return

        init_vols = list(volumes) if volumes else [0.8] * NUM_CHANNELS
        names     = load_channel_names(set_dir)
        with self._lock:
            self._set_name = set_name
            self._set_dir  = set_dir
            for i in range(NUM_CHANNELS):
                self._volumes[i]       = init_vols[i] if i < len(init_vols) else 0.8
                self._channel_names[i] = names[i]
            self._stop = threading.Event()

        self._thread = threading.Thread(
            target=self._run,
            args=(active, self._stop),
            daemon=True,
        )
        self._thread.start()
        logger.info(f"SoundscapeEngine started: {set_name} ({len(active)} channels)")

    def stop(self):
        """Stop playback and clear state."""
        self._stop_and_join()
        with self._lock:
            self._set_name = None
            self._set_dir  = None

    def set_volumes(self, volumes: list[float]):
        """Replace all 10 channel volumes in-place. Takes effect next chunk."""
        with self._lock:
            for i in range(NUM_CHANNELS):
                self._volumes[i] = float(volumes[i]) if i < len(volumes) else 0.0

    def set_volume(self, channel: int, volume: float):
        """Update a single channel's volume in-place."""
        if 0 <= channel < NUM_CHANNELS:
            with self._lock:
                self._volumes[channel] = float(volume)

    def status(self) -> dict:
        with self._lock:
            return {
                "playing":       not self._stop.is_set() and self._set_name is not None,
                "set_name":      self._set_name,
                "volumes":       list(self._volumes),
                "channel_names": list(self._channel_names),
            }

    # ── Internal ──────────────────────────────────────────────────────────

    def _stop_and_join(self):
        self._stop.set()
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2)

    def _run(self, active_channels: list[tuple[int, str | None, str | None]],
             stop_ev: threading.Event):
        procs: dict[int, subprocess.Popen] = {}
        # 256ms chunks: OS pipe buffer (~64KB) holds ~2s per channel so reads
        # return instantly; larger chunks reduce per-chunk overhead on the Pi.
        chunk = AUDIO_CHUNK * 8

        try:
            for ch_idx, a, b in active_channels:
                files = [f for f in [a, b] if f]
                if len(files) == 2 and random.random() < 0.5:
                    files = [files[1], files[0]]   # randomise a/b order each session
                proc = subprocess.Popen(
                    ["sox"] + files + [
                        "-t", "raw",
                        "-r", str(AUDIO_RATE),
                        "-e", "signed",
                        "-b", "16",
                        "-c", "1",
                        "-",
                        "repeat", "999999",
                    ],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL,
                )
                procs[ch_idx] = proc
                logger.debug(f"Channel {ch_idx} sox proc started (files: {files})")

            # Let sox pre-fill OS pipe buffers before enabling amp
            time.sleep(0.3)
            amp_enable()

            while not stop_ev.is_set():
                raw: dict[int, bytes] = {}
                for ch_idx, proc in procs.items():
                    data = proc.stdout.read(chunk)
                    if data:
                        raw[ch_idx] = data

                if not raw:
                    logger.warning("All channel procs ended unexpectedly")
                    break

                with self._lock:
                    vols = list(self._volumes)

                buffers = [
                    (raw[ch_idx], vols[ch_idx])
                    for ch_idx in raw
                    if vols[ch_idx] > 0.0
                ]

                mixed = mix_pcm(buffers)
                if mixed:
                    write_playback(mixed)

        finally:
            for p in procs.values():
                try:
                    p.kill()
                except Exception:
                    pass
            amp_disable()
            logger.info("SoundscapeEngine thread finished")
