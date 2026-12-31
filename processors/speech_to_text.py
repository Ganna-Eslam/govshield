"""Voice recording or video -> timed speech segments, with a local Whisper model. Nothing leaves this machine.

A voice file and a video go through the same code: only the audio track is read. Text shown on the screen of a
video is not read (no OCR).

Every segment has this shape:
    {"start": 5.0, "end": 8.2, "source": "speech", "text": "...", "low_confidence": False}
"""
from __future__ import annotations

import io
from functools import lru_cache

import av
from faster_whisper import WhisperModel, decode_audio
from faster_whisper.vad import VadOptions, get_speech_timestamps

SAMPLE_RATE = 16000                 # Whisper expects 16 kHz mono
MAX_BYTES = 100 * 1024 * 1024
MAX_SECONDS = 5 * 60
LOW_LOGPROB = -1.0                  # below this, the segment needs a human review
HIGH_NO_SPEECH = 0.6                # above this, there may be no speech at all
MIN_GAP = 1.5                       # seconds of speech without text that are worth a second look


class VideoRefused(ValueError):
    """The file cannot be used. `code` is one of the video.err_* keys in ui_i18n.py."""

    def __init__(self, code):
        super().__init__(code)
        self.code = code


AUDIO_TYPES = ("mp3", "wav", "m4a", "ogg", "opus", "oga", "aac", "flac", "amr")      # voice recordings
VIDEO_TYPES = ("mp4", "mov", "mkv", "webm", "3gp")


def _seconds(container) -> float:
    """Length of the audio track. Voice notes often have no length in the header: then the packets are read
    (without decoding them), so a very long file is refused before it fills the memory."""
    if container.duration:
        return container.duration / av.time_base
    last = 0.0
    for packet in container.demux(audio=0):
        if packet.pts is not None and packet.time_base:
            last = max(last, float((packet.pts + (packet.duration or 0)) * packet.time_base))
            if last > MAX_SECONDS:
                break
    return last


def load_audio(data: bytes):
    """Audio of a voice file or a video given as bytes. No temporary file is written."""
    if len(data) > MAX_BYTES:
        raise VideoRefused("size")
    try:
        with av.open(io.BytesIO(data)) as container:
            has_audio = bool(container.streams.audio)
            seconds = _seconds(container) if has_audio else 0
    except (av.FFmpegError, ValueError):
        raise VideoRefused("unreadable") from None
    if not has_audio:
        raise VideoRefused("no_audio")
    if seconds > MAX_SECONDS:
        raise VideoRefused("too_long")
    try:
        audio = decode_audio(io.BytesIO(data), sampling_rate=SAMPLE_RATE)
    except (av.FFmpegError, ValueError, IndexError):
        raise VideoRefused("unreadable") from None
    if len(audio) > MAX_SECONDS * SAMPLE_RATE:       # the header can lie about the duration
        raise VideoRefused("too_long")
    return audio


@lru_cache(maxsize=1)
def load_model(name: str, download: bool = False):
    """The app never downloads: it only uses a model that is already on this machine."""
    try:
        return WhisperModel(name, device="cpu", compute_type="int8", local_files_only=not download)
    except Exception:
        if download:
            raise
        raise VideoRefused("no_model") from None


def _run(model, audio, language, offset=0.0):
    segments, _info = model.transcribe(
        audio,
        language=language,                  # None = detect automatically
        vad_filter=True,                    # skip silence, fewer invented words
        condition_on_previous_text=False,   # one mistake does not spread to the next segment
    )
    return [{
        "start": round(s.start + offset, 2),
        "end": round(s.end + offset, 2),
        "source": "speech",
        "text": s.text.strip(),
        "low_confidence": s.avg_logprob < LOW_LOGPROB or s.no_speech_prob > HIGH_NO_SPEECH,
    } for s in segments if s.text.strip()]


def find_gaps(audio, segments):
    """(start, end) of speech that no segment covers: Whisper can drop a sentence silently."""
    speech = get_speech_timestamps(audio, VadOptions(min_silence_duration_ms=500, speech_pad_ms=200))
    gaps = []
    for part in speech:
        pos, end = part["start"] / SAMPLE_RATE, part["end"] / SAMPLE_RATE
        for s in sorted(segments, key=lambda s: s["start"]):
            if s["end"] <= pos or s["start"] >= end:
                continue
            if s["start"] - pos >= MIN_GAP:
                gaps.append((pos, s["start"]))
            pos = max(pos, s["end"])
        if end - pos >= MIN_GAP:
            gaps.append((pos, end))
    return gaps


def transcribe(audio, model, language=None):
    """Return (segments, gaps). Dropped speech is read again on its own, in its own language;
    `gaps` is what stayed without text after that, for the user to check."""
    segments = _run(model, audio, language)
    for start, end in find_gaps(audio, segments):
        piece = audio[int(start * SAMPLE_RATE):int(end * SAMPLE_RATE)]
        found = _run(model, piece, None, offset=start)
        for s in found:
            s["low_confidence"] = True          # second try: always ask the user to look
        segments += found
    segments.sort(key=lambda s: s["start"])
    return segments, [(round(a, 1), round(b, 1)) for a, b in find_gaps(audio, segments)]
