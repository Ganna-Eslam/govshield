"""Step 1 of the video feature: video -> timed speech text (local Whisper).

Usage:
    python try_transcribe.py samples/video1.mp4
    python try_transcribe.py samples/video1.mp4 --model small --lang ar

Use fake data only: the raw (unmasked) text is printed on the screen.
"""
import argparse
import sys
import time
from pathlib import Path

import av
from faster_whisper import WhisperModel, decode_audio

SAMPLE_RATE = 16000        # Whisper expects 16 kHz mono
MAX_SECONDS = 5 * 60       # longer videos are refused
LOW_LOGPROB = -1.0         # below this, the segment needs a human review
HIGH_NO_SPEECH = 0.6       # above this, there may be no speech at all


def load_audio(path):
    """Read the audio track of a video. Raises ValueError with a clear reason."""
    try:
        with av.open(str(path)) as container:
            has_audio = bool(container.streams.audio)
            seconds = (container.duration or 0) / av.time_base
    except av.FFmpegError:
        raise ValueError("cannot read this file as a video")
    if not has_audio:
        raise ValueError("the video has no audio track")
    if seconds > MAX_SECONDS:
        raise ValueError(f"the video is too long ({seconds:.0f}s, max {MAX_SECONDS}s)")
    return decode_audio(str(path), sampling_rate=SAMPLE_RATE)


def transcribe(audio, model, language=None):
    """Return a list of segments in the shape shared with the OCR part."""
    segments, _info = model.transcribe(
        audio,
        language=language,                  # None = detect automatically
        vad_filter=True,                    # skip silence, fewer invented words
        condition_on_previous_text=False,   # one mistake does not spread to the next segment
    )
    return [
        {
            "start": round(s.start, 2),
            "end": round(s.end, 2),
            "source": "speech",
            "text": s.text.strip(),
            "low_confidence": s.avg_logprob < LOW_LOGPROB or s.no_speech_prob > HIGH_NO_SPEECH,
        }
        for s in segments
    ]


def main():
    sys.stdout.reconfigure(encoding="utf-8")   # Arabic text on a Windows terminal
    parser = argparse.ArgumentParser()
    parser.add_argument("video", type=Path)
    parser.add_argument("--model", default="base", help="tiny, base, small, medium, turbo")
    parser.add_argument("--lang", default=None, help="ar, en, or leave out to detect")
    args = parser.parse_args()

    if not args.video.is_file():
        sys.exit(f"File not found: {args.video}")
    try:
        audio = load_audio(args.video)
    except ValueError as exc:
        sys.exit(f"Refused: {exc}")

    print(f"Audio: {len(audio) / SAMPLE_RATE:.1f}s. Loading model '{args.model}' ...")
    model = WhisperModel(args.model, device="cpu", compute_type="int8")

    started = time.perf_counter()
    segments = transcribe(audio, model, args.lang)
    if not segments:
        print("No speech found.")
    for s in segments:
        flag = "  <-- CHECK" if s["low_confidence"] else ""
        print(f"[{s['start']:6.2f} - {s['end']:6.2f}] {s['text']}{flag}")
    print(f"Done in {time.perf_counter() - started:.1f}s")


if __name__ == "__main__":
    main()