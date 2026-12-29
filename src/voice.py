"""Voice input helper using sounddevice + SpeechRecognition.

Note on privacy: When you press the Mic button, the recorded audio clip
is sent to Google's Speech Recognition service to convert speech to text.
"""

import re
import threading
from typing import Optional, Tuple

import numpy as np
import sounddevice as sd
import speech_recognition as sr

from src.config import DEFAULT_VOICE_SECONDS, VOICE_SAMPLE_RATE

SUPPORTED_LANGUAGES = {
    "English (India)": "en-IN",
    "Hindi": "hi-IN",
    "Punjabi": "pa-IN",
}


class VoiceError(Exception):
    """Raised when microphone recording or speech recognition fails."""


_WAKE_WORD_PATTERN = re.compile(r"^\s*(?:hey\s+zivi|he\s+zivi|hi\s+zivi|zivi)[,:\s]*(.*)$", re.IGNORECASE)


def extract_after_wake_word(text: str, wake_word_enabled: bool = False) -> Tuple[bool, str]:
    """Check optional 'Hey Zivi' wake word (off by default).

    Returns (triggered, clean_command).
    """
    clean = text.strip()
    if not wake_word_enabled:
        return True, clean
    match = _WAKE_WORD_PATTERN.match(clean)
    if not match:
        return False, ""
    return True, match.group(1).strip()


def record_and_transcribe(
    language_code: str = "en-IN",
    duration: int = DEFAULT_VOICE_SECONDS,
    stop_event: Optional[threading.Event] = None,
) -> str:
    """Record audio from the default mic and return recognized text."""
    if stop_event and stop_event.is_set():
        raise VoiceError("Stopped by user before recording.")

    try:
        total_frames = int(duration * VOICE_SAMPLE_RATE)
        recording = sd.rec(
            total_frames,
            samplerate=VOICE_SAMPLE_RATE,
            channels=1,
            dtype="int16",
        )
        # Wait in small chunks so Stop button can interrupt quickly
        elapsed = 0.0
        step = 0.2
        while elapsed < duration:
            if stop_event and stop_event.is_set():
                sd.stop()
                raise VoiceError("Recording stopped by user.")
            sd.sleep(int(step * 1000))
            elapsed += step
        sd.wait()
    except VoiceError:
        raise
    except Exception as exc:
        raise VoiceError(f"Microphone error: {exc}") from exc

    audio_bytes = np.asarray(recording, dtype=np.int16).tobytes()
    audio_data = sr.AudioData(audio_bytes, VOICE_SAMPLE_RATE, 2)

    recognizer = sr.Recognizer()
    try:
        text = recognizer.recognize_google(audio_data, language=language_code)
        return text.strip()
    except sr.UnknownValueError as exc:
        raise VoiceError("Could not understand audio. Please try again.") from exc
    except sr.RequestError as exc:
        raise VoiceError(f"Speech service error: {exc}") from exc
