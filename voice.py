import os

import requests

URL = "https://api.groq.com/openai/v1/audio/transcriptions"


def ready():
    return bool(os.getenv("GROQ_API_KEY"))


def to_text(sound, kind):
    """Turns a recording into text with Whisper, running on Groq. The recording is not saved."""
    name = "voice." + ("webm" if "webm" in kind else "wav" if "wav" in kind else "mp4")
    r = requests.post(
        URL,
        headers={"Authorization": f"Bearer {os.environ['GROQ_API_KEY'].strip()}"},
        files={"file": (name, sound, kind.split(";")[0])},
        data={"model": "whisper-large-v3-turbo", "response_format": "verbose_json"},
        timeout=30,
    )
    r.raise_for_status()
    heard = r.json()
    parts = heard.get("segments") or []
    if parts and all(p["no_speech_prob"] > 0.6 for p in parts):
        return ""  # silence, where Whisper tends to make up words
    return heard["text"].strip()
