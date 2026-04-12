import pyaudio

# ── Audio ─────────────────────────────────────────────────────────────────

AUDIO_RATE          = 16000
AUDIO_CHUNK         = 1024
AUDIO_FORMAT        = pyaudio.paInt16
AUDIO_CHANNELS      = 1
AUDIO_INPUT_DEVICE  = None  # device index for I2S mic (e.g. 2); None = default
AUDIO_OUTPUT_DEVICE = None  # device index for I2S speaker (e.g. 2); None = default

AUDIO_EXTENSIONS = frozenset({".flac", ".mp3", ".ogg", ".wav", ".m4a", ".aac"})

# ── Media directories ─────────────────────────────────────────────────────

MUSIC_DIR      = "/mnt/turtle_share/streamable_media/Music"  # one track at a time
SOUNDSCAPE_DIR = "/home/joe/soundscapes"                     # stackable looping layers

# ── GPIO pins ─────────────────────────────────────────────────────────────

SD_PIN = 17  # MAX98357A shutdown pin — must be driven high to enable amp
# Future lighting pins go here
