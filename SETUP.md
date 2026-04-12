# Mother Duck Baby Monitor — Setup Guide

## Prerequisites

- Raspberry Pi 4 (or Pi 3B+)
- Pi Camera Module (v1/v2/v3) or Pi IR Night Vision Camera
- USB microphone (or USB sound card with mic)
- Speaker connected via USB sound card or 3.5mm jack
- Raspberry Pi OS Bookworm (64-bit recommended)

---

## 1. Enable the camera interface

```bash
sudo raspi-config
# Interface Options → Camera → Enable
# (On Bookworm this may already be enabled via libcamera)
```

---

## 2. Install system dependencies

```bash
sudo apt update && sudo apt upgrade -y

# libcamera + Python bindings
sudo apt install -y python3-picamera2

# Audio
sudo apt install -y python3-pyaudio portaudio19-dev

# Python package manager
sudo apt install -y python3-pip python3-venv
```

---

## 3. Set up Python environment

```bash
cd ~
mkdir baby-monitor && cd baby-monitor

# Copy server.py and index.html into this directory

python3 -m venv venv --system-site-packages
# --system-site-packages lets picamera2 (apt-installed) be visible in venv

source venv/bin/activate
pip install fastapi uvicorn pyaudio
```

---

## 4. Test the server manually

```bash
source ~/baby-monitor/venv/bin/activate
cd ~/baby-monitor
uvicorn server:app --host 0.0.0.0 --port 8000
```

Open a browser on any device on your network:
```
http://<pi-ip-address>:8000
```

Find your Pi's IP with: `hostname -I`

---

## 5. Audio device setup

List available audio devices:
```bash
python3 -c "import pyaudio; p = pyaudio.PyAudio(); [print(i, p.get_device_info_by_index(i)['name']) for i in range(p.get_device_count())]"
```

If your mic/speaker aren't the default device, edit `server.py` and add
`input_device_index=N` / `output_device_index=N` to the `audio.open()` calls,
where `N` is the index from the list above.

---

## 6. IR camera wiring (optional)

If your IR LED ring is GPIO-controlled, uncomment and update the GPIO lines in
`server.py`:

```python
import RPi.GPIO as GPIO
IR_LED_PIN = 17  # change to your wiring
GPIO.setmode(GPIO.BCM)
GPIO.setup(IR_LED_PIN, GPIO.OUT)
```

Then in `apply_ir_mode()` uncomment the GPIO lines.

---

## 7. Run on boot with systemd

Create the service file:
```bash
sudo nano /etc/systemd/system/baby-monitor.service
```

Paste:
```ini
[Unit]
Description=Mother Duck Baby Monitor
After=network.target

[Service]
Type=simple
User=pi
WorkingDirectory=/home/pi/baby-monitor
ExecStart=/home/pi/baby-monitor/venv/bin/uvicorn server:app --host 0.0.0.0 --port 8000
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
```

Enable and start:
```bash
sudo systemctl daemon-reload
sudo systemctl enable baby-monitor
sudo systemctl start baby-monitor

# Check status
sudo systemctl status baby-monitor

# View logs
journalctl -u baby-monitor -f
```

---

## 8. Access the monitor

On any phone, tablet, or computer on your home WiFi:
```
http://<pi-ip-address>:8000
```

Tip: assign your Pi a static IP in your router's DHCP settings so the address
never changes.

---

## File structure

```
~/baby-monitor/
├── server.py      ← FastAPI backend
├── index.html     ← Web app (served by FastAPI)
└── venv/          ← Python virtual environment
```

---

## Troubleshooting

| Problem | Fix |
|---|---|
| Camera not found | Run `libcamera-hello` to test; check ribbon cable |
| Black video feed | Check camera is enabled in raspi-config |
| No audio input | Check `arecord -l` lists your mic device |
| Port 8000 in use | Change port in ExecStart and `/stream` URL |
| Browser mic blocked | Open via `http://` not `https://` — getUserMedia works on localhost |

---

## Next steps (post-MVP)

- [ ] Motion detection alerts (OpenCV or `picamera2` motion callback)
- [ ] Push notifications (ntfy.sh or Pushover)
- [ ] Temperature/humidity sensor overlay (DHT22 via GPIO)
- [ ] Recording clips to SD card on motion
- [ ] Tailscale for secure remote access without port forwarding
