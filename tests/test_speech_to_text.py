"""Reading the sound of voice files and videos. Needs requirements-video.txt; no model is loaded."""
import io

import numpy as np
import pytest

av = pytest.importorskip("av")
pytest.importorskip("faster_whisper")

import video_tab
from processors import speech_to_text as stt


def make(container_format, audio=None, video=False, seconds=2):
    """A small media file in memory: a tone, a grey picture, or both."""
    out = io.BytesIO()
    with av.open(out, "w", format=container_format) as c:
        v = None
        if video:
            v = c.add_stream("mpeg4", rate=5)
            v.width, v.height, v.pix_fmt = 64, 64, "yuv420p"
        a = c.add_stream(audio, rate=48000) if audio else None
        if v:
            for _ in range(5 * seconds):
                c.mux(v.encode(av.VideoFrame.from_ndarray(np.full((64, 64, 3), 128, np.uint8), format="rgb24")))
            c.mux(v.encode())
        if a:
            tone = (np.sin(np.arange(48000 * seconds) * 0.05) * 8000).astype(np.int16)
            frame = av.AudioFrame.from_ndarray(tone.reshape(1, -1), format="s16", layout="mono")
            frame.sample_rate = 48000
            fifo, resampler = av.AudioFifo(), av.AudioResampler(a.format.name, a.layout.name, 48000)
            for f in resampler.resample(frame):
                fifo.write(f)
            while (f := fifo.read(a.frame_size or 1024, partial=True)) is not None:
                c.mux(a.encode(f))
            c.mux(a.encode())
    return out.getvalue()


@pytest.mark.parametrize("fmt, codec, video", [
    ("wav", "pcm_s16le", False), ("ogg", "libopus", False), ("mp3", "libmp3lame", False), ("mp4", "aac", True)])
def test_voice_and_video_give_the_same_kind_of_audio(fmt, codec, video):
    audio = stt.load_audio(make(fmt, codec, video))
    assert audio.dtype == np.float32 and 1.8 < len(audio) / stt.SAMPLE_RATE < 2.3


@pytest.mark.parametrize("data, code", [(b"not media", "unreadable"), (b"", "unreadable")])
def test_bad_file_is_refused(data, code):
    with pytest.raises(stt.VideoRefused) as e:
        stt.load_audio(data)
    assert e.value.code == code


def test_silent_video_is_refused():
    with pytest.raises(stt.VideoRefused) as e:
        stt.load_audio(make("mp4", None, True))
    assert e.value.code == "no_audio"


def test_long_recording_is_refused(monkeypatch):
    monkeypatch.setattr(stt, "MAX_SECONDS", 1)
    with pytest.raises(stt.VideoRefused) as e:
        stt.load_audio(make("ogg", "libopus"))
    assert e.value.code == "too_long"


def test_the_tab_offers_the_types_the_reader_knows():
    assert video_tab.AUDIO_TYPES == stt.AUDIO_TYPES and video_tab.VIDEO_TYPES == stt.VIDEO_TYPES
