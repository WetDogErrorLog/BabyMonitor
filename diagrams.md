# Mother Duck — UML Diagrams

Rendered by GitHub, VS Code (Markdown Preview Mermaid Support), or [mermaid.live](https://mermaid.live).

---

## 1. Component Architecture

```mermaid
graph TB
    Browser["Browser\n(index.html)"]

    subgraph server["FastAPI — server.py"]
        Routes["HTTP Routes"]
        WSHandler["WebSocket Handler\n/audio"]
    end

    subgraph playback["Audio Playback"]
        MixerPlayer["soundscape.py\nMixerPlayer\n(music — 1 track)"]
        Engine["soundscape_engine/\nSoundscapeEngine\n(soundscapes — 10 ch)"]
        Discovery["discovery.py\nscan_sets / load_set_channels"]
    end

    subgraph hw["Hardware Abstraction"]
        Camera["camera.py\nMJPEGOutput ring buffer"]
        Audio["audio.py\nPyAudio + mix_pcm + write_playback"]
        Lighting["lighting.py\nGPIO stub"]
    end

    Config["config.py\n(all constants)"]

    PiCam["Pi Camera\n(CSI / OV5647)"]
    Mic["I2S Mic\n(INMP441)"]
    Amp["I2S Amp\n(MAX98357A)"]

    Browser -->|"GET /stream  (MJPEG)"| Routes
    Browser <-->|"WS /audio  (raw PCM)"| WSHandler
    Browser -->|"POST /music/*"| Routes
    Browser -->|"POST /soundscape/*"| Routes
    Browser -->|"POST /lighting/*"| Routes
    Browser -->|"POST /ir/{state}"| Routes

    Routes --> Camera
    Routes --> MixerPlayer
    Routes --> Engine
    Routes --> Lighting
    WSHandler --> Audio

    Engine --> Discovery

    PiCam --> Camera
    Mic --> Audio
    Audio --> Amp
    MixerPlayer --> Audio
    Engine --> Audio

    Config -. constants .-> Camera
    Config -. constants .-> Audio
    Config -. constants .-> MixerPlayer
    Config -. constants .-> Engine
```

---

## 2. Class Diagram

```mermaid
classDiagram
    class MJPEGOutput {
        +bytes|None frame
        +Condition condition
        +write(buf: bytes) None
    }

    class MixerPlayer {
        -list _tracks
        -Thread|None _thread
        -bool _running
        -Lock _lock
        +start(tracks: list, loop: bool) None
        +stop() None
        +set_volume(vol: float) None
        +status() dict
    }

    class SoundscapeEngine {
        -Event _stop
        -str|None _set_name
        -str|None _set_dir
        -list~float~ _volumes
        -list~str~ _channel_names
        -Lock _lock
        -Thread|None _thread
        +start(set_name, set_dir, volumes) None
        +stop() None
        +set_volumes(volumes: list~float~) None
        +set_volume(channel: int, vol: float) None
        +status() dict
        -_run(active_channels, stop_ev) None
        -_stop_and_join() None
    }

    class LightMode {
        <<enumeration>>
        OFF
        DIM
        FULL
        FADE
    }

    class audio_module {
        <<module>>
        +list audio_clients
        +Lock playback_lock
        +start_audio() None
        +stop_audio() None
        +amp_enable() None
        +amp_disable() None
        +audio_capture_thread(loop) None
        +broadcast_audio(data) coroutine
        +mix_pcm(buffers) bytes
        +write_playback(data: bytes) None
    }

    class discovery_module {
        <<module>>
        +scan_sets(soundscape_dir) list~dict~
        +load_set_channels(set_dir) list~tuple~
        +load_channel_names(set_dir) list~str~
    }

    SoundscapeEngine --> audio_module : mix_pcm()\nwrite_playback()\namp_enable/disable()
    SoundscapeEngine --> discovery_module : load_set_channels()\nload_channel_names()
    MixerPlayer --> audio_module : mix_pcm()\nwrite_playback()
```

---

## 3. Sequence: Video Stream

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server.py
    participant Out as MJPEGOutput
    participant Cam as picamera2

    B->>S: GET /stream
    S->>B: 200 multipart/x-mixed-replace (streaming)
    loop Every frame @ ~30 fps
        Cam->>Out: write(jpeg_bytes)
        Out->>Out: condition.notify_all()
        S->>Out: condition.wait() → frame
        S->>B: --frame\r\nContent-Type: image/jpeg\r\n\r\n{bytes}
    end
```

---

## 4. Sequence: WebSocket Audio (PTT talk-back + mic monitor)

```mermaid
sequenceDiagram
    participant B as Browser
    participant WS as WebSocket /audio
    participant A as audio.py
    participant Mic as I2S Mic
    participant Spk as I2S Amp

    B->>WS: connect
    WS->>A: audio_clients.append(ws)

    par Mic → Browser (continuous)
        loop Every AUDIO_CHUNK
            Mic->>A: PCM frames (capture stream)
            A->>A: broadcast_audio(data)
            A->>B: send_bytes(pcm_chunk)
            B->>B: AudioContext → play in browser
        end
    and Browser → Speaker (PTT)
        loop While PTT held
            B->>B: getUserMedia() → ScriptProcessor
            B->>WS: send_bytes(pcm_chunk)
            WS->>A: write_playback(data)
            A->>Spk: playback_stream.write(data)
        end
    end

    B->>WS: disconnect
    WS->>A: audio_clients.remove(ws)
```

---

## 5. Sequence: Soundscape Playback

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server.py
    participant E as SoundscapeEngine
    participant Sox as sox × 10 subprocesses
    participant A as audio.py
    participant Spk as I2S Amp

    B->>S: POST /soundscape/start {name, volumes}
    S->>E: start(name, set_dir, volumes)
    E->>E: load_set_channels() — discover ogg pairs
    loop Per active channel (up to 10)
        E->>Sox: Popen([sox, a.ogg, b.ogg, ..., repeat 999999])
    end
    Note over Sox: OS pipe buffers pre-fill (~300 ms)
    E->>A: amp_enable()  ← GPIO17 high

    loop Every chunk (~256 ms)
        Sox->>E: stdout.read(chunk) × N channels
        E->>E: apply per-channel volumes
        E->>A: mix_pcm([(buf, vol), ...])
        A-->>E: mixed: bytes
        E->>A: write_playback(mixed)
        A->>Spk: playback_stream.write(data)
    end

    B->>S: POST /soundscape/volumes {volumes}
    S->>E: set_volumes(volumes)
    Note over E: new volumes applied next chunk — no restart

    B->>S: POST /soundscape/stop
    S->>E: stop()
    E->>Sox: proc.kill() × N
    E->>A: amp_disable()  ← GPIO17 low
```

---

## 6. Sequence: Music Playback

```mermaid
sequenceDiagram
    participant B as Browser
    participant S as server.py
    participant MP as MixerPlayer (music_player)
    participant Sox as sox subprocess
    participant A as audio.py
    participant Spk as I2S Amp

    B->>S: POST /music/start {path, volume}
    S->>MP: start([(abs_path, volume)], loop=False)
    MP->>Sox: Popen([sox, track.mp3, -t raw ...])
    loop Until track ends
        Sox->>MP: stdout.read(chunk)
        MP->>A: mix_pcm([(buf, vol)])
        A-->>MP: scaled: bytes
        MP->>A: write_playback(scaled)
        A->>Spk: playback_stream.write(data)
    end

    B->>S: POST /music/volume {volume}
    S->>MP: set_volume(vol)

    B->>S: POST /music/stop
    S->>MP: stop()
    MP->>Sox: proc.kill()
```

---

## 7. Hardware Wiring

```mermaid
graph TB
    subgraph Pi["Raspberry Pi 3B+"]
        P1["Pin 1 — 3.3V"]
        P2["Pin 2 — 5V"]
        P6["Pin 6 — GND"]
        P11["Pin 11 — GPIO17\nSD_MODE (amp enable)"]
        P12["Pin 12 — GPIO18\nBCK / SCK (I2S bit clock)"]
        P35["Pin 35 — GPIO19\nLRCK / WS (I2S word select)"]
        P38["Pin 38 — GPIO20\nDIN (mic data → Pi)"]
        P40["Pin 40 — GPIO21\nDOUT (Pi audio → amp)"]
        CSI["CSI ribbon"]
    end

    subgraph BB["Breadboard (shared clock fan-out)"]
        RBCK["Row A — BCK"]
        RLRCK["Row B — LRCK"]
    end

    subgraph MIC["INMP441 (I2S Microphone)"]
        MIC_VDD["VDD"]
        MIC_GND["GND"]
        MIC_SCK["SCK"]
        MIC_WS["WS"]
        MIC_SD["SD (data out)"]
        MIC_LR["L/R (channel sel)"]
    end

    subgraph AMP["MAX98357A (I2S Amplifier)"]
        AMP_VIN["VIN"]
        AMP_GND["GND"]
        AMP_BCLK["BCLK"]
        AMP_LRC["LRC"]
        AMP_DIN["DIN (data in)"]
        AMP_SD["SD_MODE"]
        AMP_OUTP["OUT+"]
        AMP_OUTM["OUT−"]
    end

    subgraph CAM["OV5647 IR Camera"]
        CAM_CSI["CSI ribbon"]
    end

    SPK_P["Speaker (+)"]
    SPK_M["Speaker (−)"]
    IR["IR LED board\n(always on)"]

    %% Power
    P1 --> MIC_VDD
    P2 --> AMP_VIN
    P2 --> IR
    P6 --> MIC_GND
    P6 --> AMP_GND
    P6 --> MIC_LR
    P6 --> IR

    %% Shared clocks via breadboard
    P12 --> RBCK
    P35 --> RLRCK
    RBCK --> AMP_BCLK
    RBCK --> MIC_SCK
    RLRCK --> AMP_LRC
    RLRCK --> MIC_WS

    %% Point-to-point data
    P38 --> MIC_SD
    P40 --> AMP_DIN
    P11 --> AMP_SD

    %% Camera
    CSI --> CAM_CSI

    %% Speaker output
    AMP_OUTP --> SPK_P
    AMP_OUTM --> SPK_M
```
