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
import queue as _queue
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

    @staticmethod
    def _channel_reader(proc: subprocess.Popen, q: _queue.Queue,
                        chunk: int, stop_ev: threading.Event):
        """Read PCM from one sox subprocess and push chunks onto a queue.
        Runs in its own thread so all channels decode in parallel."""
        while not stop_ev.is_set():
            data = proc.stdout.read(chunk)
            if not data:
                break
            try:
                q.put(data, timeout=2.0)
            except _queue.Full:
                pass
        try:
            q.put(b"", timeout=1.0)  # EOF sentinel
        except _queue.Full:
            pass

    def _run(self, active_channels: list[tuple[int, str | None, str | None]],
             stop_ev: threading.Event):
        procs:  dict[int, subprocess.Popen]  = {}
        queues: dict[int, _queue.Queue]      = {}
        chunk = AUDIO_CHUNK * 2  # bytes (int16 = 2 bytes/sample)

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
                q = _queue.Queue(maxsize=8)  # ~500ms buffer per channel
                queues[ch_idx] = q
                threading.Thread(
                    target=SoundscapeEngine._channel_reader,
                    args=(proc, q, chunk, stop_ev),
                    daemon=True,
                ).start()
                logger.debug(f"Channel {ch_idx} sox proc started (files: {files})")

            # Pre-fill buffers before enabling amp — eliminates startup pops
            time.sleep(0.3)
            amp_enable()

            live = set(queues.keys())

            while not stop_ev.is_set() and live:
                # Non-blocking drain: reader threads keep queues filled in parallel
                raw:  dict[int, bytes] = {}
                dead: set[int]         = set()

                for ch_idx in live:
                    try:
                        data = queues[ch_idx].get_nowait()
                        if data:
                            raw[ch_idx] = data
                        else:
                            dead.add(ch_idx)  # EOF sentinel
                    except _queue.Empty:
                        pass

                live -= dead

                if not raw:
                    if live:
                        time.sleep(0.001)  # yield briefly; reader threads will fill queues
                    else:
                        logger.warning("All channel procs ended unexpectedly")
                    continue

                # Snapshot volumes under lock (fast — just a list copy)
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
