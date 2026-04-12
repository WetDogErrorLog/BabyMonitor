# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**Mother Duck** is a Raspberry Pi baby monitor that streams live MJPEG video and bidirectional I2S audio to browsers over a local network.

## Running the Server

```bash
# Activate virtualenv (created at ~/baby-monitor/venv per SETUP.md)
source ~/baby-monitor/venv/bin/activate

# Run development server (from the baby_monitor/ directory)
uvicorn server:app --host 0.0.0.0 --port 8000

# View logs when running as a systemd service
journalctl -u baby-monitor -f
```

Dependencies: `fastapi`, `uvicorn`, `pyaudio`, `picamera2` (Pi-only). Install via:
```bash
pip install fastapi uvicorn pyaudio
# picamera2 requires --system-site-packages venv on Raspberry Pi OS
```

## File Structure

```
baby_monitor/
  config.py                      — all constants (audio settings, media dirs, GPIO pins)
  camera.py                      — MJPEGOutput ring buffer, start_camera(), apply_ir_mode()
  audio.py                       — PyAudio setup, capture thread, write_playback(), mix_pcm()
  soundscape.py                  — MixerPlayer class, scan_music(), music_player singleton
  soundscape_engine/
    __init__.py                  — exports SoundscapeEngine
    discovery.py                 — scan_sets(), load_set_channels()
    engine.py                    — SoundscapeEngine class (10-channel mixer)
  lighting.py                    — stub: GPIO light mode enum and setter (not yet wired to hardware)
  server.py                      — thin FastAPI app: lifespan, all routes, WebSocket handler
  index.html                     — single-file frontend, no build step
```

`server.py` imports from all other modules. No circular dependencies. Run with
`uvicorn server:app` from this directory — Python resolves sibling modules automatically.

## Architecture

### Backend modules

**config.py** — single source of truth for all tunable constants:
- `AUDIO_RATE / AUDIO_CHUNK / AUDIO_FORMAT / AUDIO_CHANNELS` — PCM format (16-bit, 16 kHz, mono)
- `AUDIO_INPUT_DEVICE / AUDIO_OUTPUT_DEVICE` — PyAudio device indices (None = OS default)
- `MUSIC_DIR` — NAS share path, one track plays at a time
- `SOUNDSCAPE_DIR` — local Pi path (`~/soundscapes/`), one set plays at a time
- `SD_PIN = 17` — MAX98357A shutdown pin, driven high at startup to enable amp

**camera.py** — picamera2 MJPEG streaming via a thread-safe `MJPEGOutput` ring buffer

**audio.py** — `write_playback(data)` is the single pipe to the I2S speaker; all audio output
(PTT from browser, music, soundscapes) calls this function via the shared `playback_lock`.
Also exports `mix_pcm(buffers)` — sum int16 PCM with per-buffer volume scaling.

**soundscape.py** — `MixerPlayer` runs one sox subprocess per track, mixes PCM chunks
with per-track volume scaling, writes to the speaker. Singleton:
- `music_player` — one track at a time, `loop=False`

**soundscape_engine/** — mynoise.net soundscape playback package:
- `discovery.scan_sets(dir)` — scans for set subdirectories containing `_Na.ogg`/`_Nb.ogg` files
- `discovery.load_set_channels(dir)` — returns 10 `(a_path|None, b_path|None)` tuples
- `SoundscapeEngine` — one set at a time; 10 sox subprocesses (one per channel pair), mixer
  thread reads all, applies per-channel volume from a shared list, calls `mix_pcm()`.
  Volume changes take effect within ~64ms without restarting procs.

**Soundscape set format** (mynoise.net):
```
~/soundscapes/
  fin_whale/          ← set directory
    0a.ogg  0b.ogg    ← channel 0  (one slider controls both)
    ...
    9a.ogg  9b.ogg    ← channel 9
  fin_whale.svg       ← optional icon (alongside dir, not inside it)
```

**lighting.py** — stub only; GPIO PWM implementation is future work

### Routes

| Method | Path | Description |
|---|---|---|
| GET | `/` | index.html |
| GET | `/stream` | MJPEG video stream |
| GET | `/status` | camera state + IR mode |
| POST | `/ir/{on\|off}` | toggle night vision |
| GET | `/music/tracks` | list all tracks from MUSIC_DIR |
| POST | `/music/start` | `{path, volume}` — play a track |
| POST | `/music/stop` | stop music |
| GET | `/music/status` | current music state |
| GET | `/soundscape/sets` | list sets from SOUNDSCAPE_DIR `[{name, has_icon}]` |
| GET | `/soundscape/icon/{name}` | serve `{name}.svg` from SOUNDSCAPE_DIR |
| POST | `/soundscape/start` | `{name, volumes?: [float×10]}` — load + play set |
| POST | `/soundscape/stop` | stop soundscape |
| POST | `/soundscape/volumes` | `{volumes: [float×10]}` — update mix live |
| GET | `/soundscape/status` | `{playing, set_name, volumes: [float×10]}` |
| POST | `/lighting/{mode}` | stub: off / dim / full / fade |
| GET | `/lighting/status` | stub: current mode |
| WS | `/audio` | bidirectional PCM audio (PTT) |

### Soundscape SVG icon convention

Place `{set_name}.svg` in `SOUNDSCAPE_DIR` alongside the set subdirectory (not inside it).
The server detects it automatically — no code change needed to add new icons.

### Data flow
```
Pi Camera → picamera2 → MJPEGOutput → /stream → <img> in browser

I2S mic  → PyAudio thread → WebSocket broadcast → AudioContext → browser speaker
Browser mic → getUserMedia → ScriptProcessor → WebSocket → write_playback() → I2S speaker

Music:     sox subprocess → MixerPlayer thread → mix_pcm() → write_playback() → I2S speaker
Soundscape: 10 sox subprocesses → SoundscapeEngine thread → mix_pcm() → write_playback() → I2S speaker
```

## Hardware Context

Raspberry Pi 3B+:
- Pi Camera OV5647 (CSI ribbon, libcamera stack)
- MAX98357A I2S amp: BCLK=GPIO18, LRC=GPIO19, DIN=GPIO21, SD=GPIO17
- INMP441 mic (not yet wired): SCK=GPIO18, WS=GPIO19, SD=GPIO20

See `wiring_diagram.txt` for exact pinout and `/boot/config.txt` device tree overlays.

**SD pin**: `audio.start_audio()` runs `raspi-gpio set 17 op dh` at server startup —
no manual step required.

## No Tests or Linter

Manual testing requires physical Raspberry Pi hardware. There is no test suite or linter.
