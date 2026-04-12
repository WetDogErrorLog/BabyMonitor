"""
Mother Duck Baby Monitor — main server
Run with: uvicorn server:app --host 0.0.0.0 --port 8000
"""

import asyncio
import logging
import os
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, HTMLResponse, Response, StreamingResponse

import audio
import camera as cam
from config import MUSIC_DIR, SOUNDSCAPE_DIR
from lighting import LightMode, get_mode as get_light_mode, set_mode as set_light_mode
from soundscape import music_player, scan_music
from soundscape_engine import SoundscapeEngine
from soundscape_engine.discovery import scan_sets

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ── Shared state ──────────────────────────────────────────────────────────

stream_output     = cam.MJPEGOutput()
_camera: cam.Picamera2 | None = None
_ir_mode          = False
soundscape_engine = SoundscapeEngine()


# ── App lifecycle ─────────────────────────────────────────────────────────

@asynccontextmanager
async def lifespan(app: FastAPI):
    global _camera
    _camera = cam.start_camera(stream_output)
    audio.start_audio()
    loop = asyncio.get_event_loop()
    threading.Thread(target=audio.audio_capture_thread, args=(loop,), daemon=True).start()
    yield
    music_player.stop()
    soundscape_engine.stop()
    if _camera:
        _camera.stop_recording()
        _camera.close()
    audio.stop_audio()


app = FastAPI(title="Mother Duck", lifespan=lifespan)


# ── Core routes ───────────────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def root():
    with open("index.html") as f:
        return f.read()


@app.get("/stream")
def video_stream():
    return StreamingResponse(
        cam.mjpeg_frame_generator(stream_output),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/status")
def status():
    return {"ir_mode": _ir_mode, "camera_running": _camera is not None}


@app.post("/ir/{state}")
def toggle_ir(state: str):
    global _ir_mode
    _ir_mode = cam.apply_ir_mode(_camera, state.lower() in ("on", "true", "1"))
    return {"ir_mode": _ir_mode}


# ── Music routes ──────────────────────────────────────────────────────────

@app.get("/music/tracks")
def music_tracks():
    return {"tracks": scan_music()}


@app.post("/music/start")
async def music_start(req: Request):
    body     = await req.json()
    rel      = body.get("path", "")
    volume   = float(body.get("volume", 0.8))
    abs_path = os.path.abspath(os.path.join(MUSIC_DIR, rel))
    if not abs_path.startswith(os.path.abspath(MUSIC_DIR) + os.sep):
        return Response(status_code=400, content="Invalid path")
    if not os.path.isfile(abs_path):
        return Response(status_code=404, content="Track not found")
    music_player.start([(abs_path, volume)], loop=False)
    return {"playing": True, "track": rel, "volume": volume}


@app.post("/music/volume")
async def music_volume(req: Request):
    body = await req.json()
    music_player.set_volume(float(body.get("volume", 0.8)))
    return {"volume": body.get("volume")}


@app.post("/music/stop")
def music_stop():
    music_player.stop()
    return {"playing": False}


@app.get("/music/status")
def music_status():
    s = music_player.status()
    tracks = []
    for t in s["tracks"]:
        try:
            rel = os.path.relpath(t["path"], MUSIC_DIR)
        except ValueError:
            rel = t["path"]
        tracks.append({"path": rel, "volume": t["volume"]})
    return {"playing": s["playing"], "track": tracks[0] if tracks else None}


# ── Soundscape routes ─────────────────────────────────────────────────────

@app.get("/soundscape/sets")
def soundscape_sets():
    return {"sets": scan_sets(SOUNDSCAPE_DIR)}


@app.get("/soundscape/icon/{name}")
def soundscape_icon(name: str):
    if os.sep in name or ".." in name or "/" in name:
        return Response(status_code=400)
    path = os.path.join(SOUNDSCAPE_DIR, name + ".svg")
    if not os.path.isfile(path):
        return Response(status_code=404)
    return FileResponse(path, media_type="image/svg+xml")


@app.post("/soundscape/start")
async def soundscape_start(req: Request):
    """Load a set by name and begin playback with optional initial volumes."""
    body    = await req.json()
    name    = body.get("name", "")
    volumes = body.get("volumes")  # optional list[float] of length 10

    if os.sep in name or ".." in name or "/" in name:
        return Response(status_code=400, content="Invalid name")
    set_dir = os.path.join(SOUNDSCAPE_DIR, name)
    if not os.path.isdir(set_dir):
        return Response(status_code=404, content="Set not found")

    soundscape_engine.start(name, set_dir, volumes)
    return soundscape_engine.status()


@app.post("/soundscape/stop")
def soundscape_stop():
    soundscape_engine.stop()
    return {"playing": False, "set_name": None, "volumes": [0.0] * 10}


@app.post("/soundscape/volumes")
async def soundscape_volumes(req: Request):
    """Update all 10 channel volumes live without restarting playback."""
    body    = await req.json()
    volumes = body.get("volumes", [])
    soundscape_engine.set_volumes(volumes)
    return soundscape_engine.status()


@app.get("/soundscape/status")
def soundscape_status():
    return soundscape_engine.status()


# ── Lighting routes (stub) ────────────────────────────────────────────────

@app.post("/lighting/{mode}")
def lighting_set(mode: str):
    try:
        set_light_mode(LightMode(mode.lower()))
        return {"mode": get_light_mode().value}
    except ValueError:
        return Response(status_code=400, content=f"Unknown mode: {mode}")


@app.get("/lighting/status")
def lighting_status():
    return {"mode": get_light_mode().value}


# ── WebSocket: two-way audio (PTT) ────────────────────────────────────────

@app.websocket("/audio")
async def audio_ws(ws: WebSocket):
    await ws.accept()
    audio.audio_clients.append(ws)
    logger.info(f"Audio client connected ({len(audio.audio_clients)} total)")
    loop = asyncio.get_event_loop()
    try:
        while True:
            data = await ws.receive_bytes()
            loop.run_in_executor(None, audio.write_playback, data)
    except WebSocketDisconnect:
        pass
    finally:
        if ws in audio.audio_clients:
            audio.audio_clients.remove(ws)
        logger.info(f"Audio client disconnected ({len(audio.audio_clients)} total)")
