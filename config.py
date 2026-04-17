import pyaudio

# ── Audio ─────────────────────────────────────────────────────────────────

AUDIO_RATE          = 48000
AUDIO_CHUNK         = 1024
AUDIO_FORMAT        = pyaudio.paInt32
AUDIO_CHANNELS      = 2
AUDIO_INPUT_DEVICE  = 1     # Google Voice HAT (hw:1,0)
AUDIO_OUTPUT_DEVICE = 1     # Google Voice HAT (hw:1,0)

AUDIO_EXTENSIONS = frozenset({".flac", ".mp3", ".ogg", ".wav", ".m4a", ".aac"})

# ── Media directories ─────────────────────────────────────────────────────

MUSIC_DIR      = "/home/joe/music"  # one track at a time
SOUNDSCAPE_DIR = "/home/joe/soundscapes"                     # stackable looping layers

# ── GPIO pins ─────────────────────────────────────────────────────────────

SD_PIN = 17  # MAX98357A shutdown pin — must be driven high to enable amp
# Future lighting pins go here
