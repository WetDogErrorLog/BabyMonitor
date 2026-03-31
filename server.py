"""
Shepherd Baby Monitor Server
Run with: uvicorn server:app --host 0.0.0.0 --port 8000

To find audio device indices:
  python3 -c "import pyaudio; p=pyaudio.PyAudio(); [print(i, p.get_device_info_by_index(i)['name']) for i in range(p.get_device_count())]"
"""

import asyncio
import io
import logging
import threading
import time
from contextlib import asynccontextmanager

import pyaudio
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from fastapi.responses import HTMLResponse, StreamingResponse
from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

AUDIO_RATE          = 16000
AUDIO_CHUNK         = 1024
AUDIO_FORMAT        = pyaudio.paInt16
AUDIO_CHANNELS      = 1
AUDIO_INPUT_DEVICE  = None  # set to device index for I2S mic, e.g. 2
AUDIO_OUTPUT_DEVICE = None  # set to device index for I2S speaker, e.g. 2

# ---------------------------------------------------------------------------
# Global state
# ---------------------------------------------------------------------------

camera: Picamera2 | None = None
ir_mode: bool = False

audio = pyaudio.PyAudio()
audio_clients: list[WebSocket] = []
audio_lock = asyncio.Lock()

playback_stream = None
playback_lock   = threading.Lock()


# ---------------------------------------------------------------------------
# MJPEG output
# ---------------------------------------------------------------------------

class MJPEGOutput(io.BufferedIOBase):
    def __init__(self):
        self.frame: bytes | None = None
        self.condition = threading.Condition()

    def write(self, buf: bytes):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


stream_output = MJPEGOutput()


def mjpeg_frame_generator():
    while True:
        with stream_output.condition:
            stream_output.condition.wait()
            frame = stream_output.frame
        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"


# ---------------------------------------------------------------------------
# Camera
# ---------------------------------------------------------------------------

def start_camera():
    global camera
    camera = Picamera2()
    config = camera.create_video_configuration(
        main={"size": (1280, 720), "format": "RGB888"},
        controls={"FrameRate": 30},
    )
    camera.configure(config)
    camera.start_recording(MJPEGEncoder(), FileOutput(stream_output))
    logger.info("Camera started")


def apply_ir_mode(enabled: bool):
    global ir_mode
    ir_mode = enabled
    if camera is None:
        return
    if enabled:
        camera.set_controls({
            "AwbEnable": False,
            "ColourGains": (1.0, 1.0),
            "AeEnable": True,
            "Brightness": 0.1,
            "Contrast": 1.2,
        })
        # GPIO.output(IR_LED_PIN, GPIO.HIGH)
    else:
        camera.set_controls({
            "AwbEnable": True,
            "AeEnable": True,
            "Brightness": 0.0,
            "Contrast": 1.0,
        })
        # GPIO.output(IR_LED_PIN, GPIO.LOW)
    logger.info(f"IR mode {'enabled' if enabled else 'disabled'}")


# ---------------------------------------------------------------------------
# Audio
# ---------------------------------------------------------------------------

def start_audio():
    global playback_stream
    playback_stream = audio.open(
        format=AUDIO_FORMAT,
        channels=AUDIO_CHANNELS,
        rate=AUDIO_RATE,
        output=True,
        output_device_index=AUDIO_OUTPUT_DEVICE,
        frames_per_buffer=AUDIO_CHUNK,
    )
    logger.info("Audio playback ready")


def audio_capture_thread(loop: asyncio.AbstractEventLoop):
    stream = audio.open(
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


def write_playback(data: bytes):
    with playback_lock:
        if playback_stream:
            playback_stream.write(data)


# ---------------------------------------------------------------------------
# App lifecycle
# ---------------------------------------------------------------------------

@asynccontextmanager
async def lifespan(app: FastAPI):
    start_camera()
    start_audio()
    loop = asyncio.get_event_loop()
    threading.Thread(target=audio_capture_thread, args=(loop,), daemon=True).start()
    yield
    if camera:
        camera.stop_recording()
        camera.close()
    if playback_stream:
        playback_stream.stop_stream()
        playback_stream.close()
    audio.terminate()


app = FastAPI(title="Shepherd", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def root():
    with open("index.html") as f:
        return f.read()


@app.get("/stream")
def video_stream():
    return StreamingResponse(
        mjpeg_frame_generator(),
        media_type="multipart/x-mixed-replace; boundary=frame",
    )


@app.get("/status")
def status():
    return {"ir_mode": ir_mode, "camera_running": camera is not None}


@app.post("/ir/{state}")
def toggle_ir(state: str):
    apply_ir_mode(state.lower() in ("on", "true", "1"))
    return {"ir_mode": ir_mode}


# ---------------------------------------------------------------------------
# WebSocket: two-way audio
# ---------------------------------------------------------------------------

@app.websocket("/audio")
async def audio_ws(ws: WebSocket):
    await ws.accept()
    audio_clients.append(ws)
    logger.info(f"Audio client connected ({len(audio_clients)} total)")
    loop = asyncio.get_event_loop()
    try:
        while True:
            data = await ws.receive_bytes()
            loop.run_in_executor(None, write_playback, data)
    except WebSocketDisconnect:
        pass
    finally:
        if ws in audio_clients:
            audio_clients.remove(ws)
        logger.info(f"Audio client disconnected ({len(audio_clients)} total)")
