# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

**NightWatch** is a Raspberry Pi baby monitor that streams live MJPEG video and bidirectional I2S audio to browsers over a local network. The entire application is two files: `server.py` (FastAPI backend) and `index.html` (vanilla JS frontend).

## Running the Server

```bash
# Activate virtualenv (created at ~/baby-monitor/venv per SETUP.md)
source ~/baby-monitor/venv/bin/activate

# Run development server
uvicorn server:app --host 0.0.0.0 --port 8000

# View logs when running as a systemd service
journalctl -u baby-monitor -f
```

Dependencies: `fastapi`, `uvicorn`, `pyaudio`, `picamera2` (Pi-only). Install via:
```bash
pip install fastapi uvicorn pyaudio
# picamera2 requires --system-site-packages venv on Raspberry Pi OS
```

## Architecture

### Backend (`server.py`)
- **`/stream`** — MJPEG video endpoint; `picamera2` encodes frames into a thread-safe `MJPEGOutput` ring buffer shared across clients
- **`/ws/audio`** — WebSocket endpoint for bidirectional audio; a background thread captures from I2S mic and broadcasts raw PCM to all connected clients; inbound binary frames are played back via I2S speaker
- **`/ir`** — POST endpoint to toggle night vision (adjusts picamera2 exposure/white-balance controls)
- Audio format: 16-bit signed, 16 kHz, mono; transported as raw binary WebSocket frames

### Frontend (`index.html`)
Single-file, no build step. Uses the Web Audio API (`AudioContext` + `ScriptProcessorNode`) to decode incoming PCM and encode outgoing mic audio. Push-to-talk sends mic chunks via WebSocket. The UI is self-contained CSS with a dark cyberpunk theme.

### Data flow
```
Pi Camera → picamera2 → MJPEGOutput buffer → /stream → <img> in browser

I2S mic → PyAudio thread → WebSocket broadcast → AudioContext → browser speaker
Browser mic → getUserMedia → ScriptProcessor → WebSocket → PyAudio playback → I2S speaker
```

## Hardware Context

This runs on Raspberry Pi (tested on 4 and 3B+) with:
- Pi Camera Module (CSI ribbon, libcamera stack)
- ICS-43434 MEMS microphone over I2S (BCK=GPIO18, LRCK=GPIO19, DOUT=GPIO21)
- MAX98357A I2S speaker amplifier (DIN=GPIO20)

See `wiring_diagram.txt` for exact pinout and `/boot/config.txt` device tree overlays required.

## No Tests or Linter

There is no test suite or linter configured. Manual testing requires physical Raspberry Pi hardware with camera and audio peripherals attached.
