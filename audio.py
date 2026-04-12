import array
import asyncio
import logging
import subprocess
import threading
import time

import pyaudio

from config import (
    AUDIO_RATE, AUDIO_CHUNK, AUDIO_FORMAT, AUDIO_CHANNELS,
    AUDIO_INPUT_DEVICE, AUDIO_OUTPUT_DEVICE, SD_PIN,
)

logger = logging.getLogger(__name__)

# ── Shared state ──────────────────────────────────────────────────────────

pa = pyaudio.PyAudio()
audio_clients: list = []   # list[WebSocket] — appended/removed by server.py WebSocket handler
audio_lock    = asyncio.Lock()

playback_stream = None
playback_lock   = threading.Lock()


# ── Startup / shutdown ────────────────────────────────────────────────────

def amp_enable():
    """Drive SD pin high — enables the MAX98357A amp."""
    try:
        subprocess.run(["raspi-gpio", "set", str(SD_PIN), "dh"],
                       check=True, capture_output=True)
    except Exception as e:
        logger.warning(f"amp_enable failed: {e}")


def amp_disable():
    """Drive SD pin low — mutes the MAX98357A amp (eliminates idle hum)."""
    try:
        subprocess.run(["raspi-gpio", "set", str(SD_PIN), "dl"],
                       check=True, capture_output=True)
    except Exception as e:
        logger.warning(f"amp_disable failed: {e}")


def start_audio():
    global playback_stream
    try:
        # Configure pin as output, start low (amp muted until playback begins)
        subprocess.run(
            ["raspi-gpio", "set", str(SD_PIN), "op", "dl"],
            check=True, capture_output=True,
        )
        logger.info(f"SD pin configured (GPIO{SD_PIN} output, low — amp muted)")
    except Exception as e:
        logger.warning(f"Could not configure SD pin: {e}")

    playback_stream = pa.open(
        format=AUDIO_FORMAT,
        channels=AUDIO_CHANNELS,
        rate=AUDIO_RATE,
        output=True,
        output_device_index=AUDIO_OUTPUT_DEVICE,
        frames_per_buffer=AUDIO_CHUNK,
    )
    logger.info("Audio playback stream opened")


def stop_audio():
    global playback_stream
    if playback_stream:
        playback_stream.stop_stream()
        playback_stream.close()
        playback_stream = None
    pa.terminate()


# ── Capture (mic → WebSocket clients) ────────────────────────────────────

def audio_capture_thread(loop: asyncio.AbstractEventLoop):
    stream = pa.open(
        format=AUDIO_FORMAT,
        channels=AUDIO_CHANNELS,
        rate=AUDIO_RATE,
        input=True,
        input_device_index=AUDIO_INPUT_DEVICE,
        frames_per_buffer=AUDIO_CHUNK,
    )
    logger.info("Audio capture started")
    while True:
        try:
            data = stream.read(AUDIO_CHUNK, exception_on_overflow=False)
            if audio_clients:
                asyncio.run_coroutine_threadsafe(broadcast_audio(data), loop)
        except Exception as e:
            logger.error(f"Audio capture error: {e}")
            time.sleep(0.1)


async def broadcast_audio(data: bytes):
    async with audio_lock:
        dead = []
        for ws in audio_clients:
            try:
                await ws.send_bytes(data)
            except Exception:
                dead.append(ws)
        for ws in dead:
            audio_clients.remove(ws)


# ── PCM mixing ────────────────────────────────────────────────────────────

def mix_pcm(buffers: list[tuple[bytes, float]]) -> bytes:
    """Sum int16 PCM buffers with per-buffer volume scaling, clipping to int16.
    Uses a 32-bit accumulator to prevent overflow before clipping.
    Shared by MixerPlayer (music) and SoundscapeEngine."""
    if not buffers:
        return b""
    n = min(len(b) for b, _ in buffers) & ~1  # round down to even byte count
    if n == 0:
        return b""
    acc = array.array("l", [0] * (n // 2))    # int32 accumulator
    for buf, vol in buffers:
        src = array.array("h", buf[:n])
        for i in range(len(acc)):
            acc[i] += int(src[i] * vol)
    result = array.array("h", [max(-32768, min(32767, v)) for v in acc])
    return result.tobytes()


# ── Playback (anything → I2S speaker) ────────────────────────────────────

def write_playback(data: bytes):
    """Write raw PCM bytes to the I2S speaker. Blocks until hardware consumes the chunk.
    Called by the WebSocket PTT handler and the soundscape/music mixer thread."""
    with playback_lock:
        if playback_stream:
            playback_stream.write(data)
