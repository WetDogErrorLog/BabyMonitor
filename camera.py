import io
import logging
import threading

from picamera2 import Picamera2
from picamera2.encoders import MJPEGEncoder
from picamera2.outputs import FileOutput

logger = logging.getLogger(__name__)


class MJPEGOutput(io.BufferedIOBase):
    """Thread-safe ring buffer that receives encoded MJPEG frames from picamera2."""

    def __init__(self):
        self.frame: bytes | None = None
        self.condition = threading.Condition()

    def write(self, buf: bytes):
        with self.condition:
            self.frame = buf
            self.condition.notify_all()


def mjpeg_frame_generator(stream_output: MJPEGOutput):
    while True:
        with stream_output.condition:
            stream_output.condition.wait()
            frame = stream_output.frame
        yield b"--frame\r\nContent-Type: image/jpeg\r\n\r\n" + frame + b"\r\n"


def start_camera(stream_output: MJPEGOutput) -> Picamera2:
    camera = Picamera2()
    config = camera.create_video_configuration(
        main={"size": (1280, 720), "format": "RGB888"},
        controls={"FrameRate": 30},
    )
    camera.configure(config)
    camera.start_recording(MJPEGEncoder(), FileOutput(stream_output))
    logger.info("Camera started")
    return camera


def apply_ir_mode(camera: Picamera2 | None, enabled: bool) -> bool:
    if camera is None:
        return enabled
    if enabled:
        camera.set_controls({
            "AwbEnable":   False,
            "ColourGains": (1.0, 1.0),
            "AeEnable":    True,
            "Brightness":  0.1,
            "Contrast":    1.2,
        })
    else:
        camera.set_controls({
            "AwbEnable":  True,
            "AeEnable":   True,
            "Brightness": 0.0,
            "Contrast":   1.0,
        })
    logger.info(f"IR mode {'enabled' if enabled else 'disabled'}")
    return enabled
