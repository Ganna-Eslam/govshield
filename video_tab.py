"""Streamlit tab: voice recording or video -> speech text -> the user fixes it -> mask -> de-mask the AI reply.

A video is treated like a voice recording: only its sound is used, the picture is not read (no OCR).
The file and the raw text stay on this machine; only the masked text is meant to be sent.
"""
from __future__ import annotations

import hashlib

import pandas as pd

from processors.speech_normalize import normalize_segments, normalize_speech

MODELS = ("small", "base")
# the same lists as in processors/speech_to_text.py, which needs the optional speech library to import
AUDIO_TYPES = ("mp3", "wav", "m4a", "ogg", "opus", "oga", "aac", "flac", "amr")
VIDEO_TYPES = ("mp4", "mov", "mkv", "webm", "3gp")
SPEECH_LANGS = ("auto", "ar", "en")
STATE_KEYS = ("video_id", "video_segments", "video_gaps", "video_masked", "video_restored", "video_reply")


def clear_state(state) -> None:
    for key in STATE_KEYS:
        state.pop(key, None)


def _clock(seconds: float) -> str:
    return f"{int(seconds) // 60:02d}:{int(seconds) % 60:02d}"


def mask_rows(rows, protect) -> dict:
    """Mask every row or nothing: one blocked row blocks the whole text (fail-closed).

    rows: [(start, text)], protect: text -> {"status", "safe_text" | "reason", "count"}."""
    lines, count = [], 0
    for start, text in rows:
        text = normalize_speech(str(text or "").strip())      # the user may have typed "صفر واحد ..."
        if not text:
            continue
        result = protect(text)
        if result["status"] != "protected":
            return {"status": "blocked", "reason": result["reason"], "at": _clock(start)}
        lines.append(f"[{_clock(start)}] {result['safe_text']}")
        count += result.get("count", 0)
    if not lines:
        return {"status": "empty"}
    return {"status": "protected", "safe_text": "\n".join(lines), "count": count}


def is_voice(filename: str) -> bool:
    return str(filename).rsplit(".", 1)[-1].lower() in AUDIO_TYPES


def _transcribe(data: bytes, model_name: str, language: str):
    from processors.speech_to_text import load_audio, load_model, transcribe

    audio = load_audio(data)
    segments, gaps = transcribe(audio, load_model(model_name), None if language == "auto" else language)
    return normalize_segments(segments), gaps


def _error_text(t, exc) -> str:
    if isinstance(exc, ImportError):
        return t("video.err_library")
    return {
        "size": t("video.err_size"), "unreadable": t("video.err_unreadable"),
        "no_audio": t("video.err_no_audio"), "too_long": t("video.err_too_long"),
        "no_model": t("video.err_no_model"),
    }.get(getattr(exc, "code", None), t("video.err_unknown", kind=type(exc).__name__))


def render(st, t, protect, restore) -> None:
    state = st.session_state
    st.subheader(t("video.subheader"))
    st.caption(t("video.privacy_note"))
    if protect is None:
        st.error(t("video.no_engine"))
        return

    up = st.file_uploader(t("video.upload"), type=[*AUDIO_TYPES, *VIDEO_TYPES], key="video_upload",
                          max_upload_size=100)
    if up is None:
        clear_state(state)
        st.info(t("video.upload_first"))
        return
    data, voice = up.getvalue(), is_voice(up.name)
    st.caption(t("video.kind_voice") if voice else t("video.kind_video"))
    video_id = hashlib.sha256(data).hexdigest()
    if state.get("video_id") != video_id:                     # a new file: drop the old text
        clear_state(state)
        state["video_id"] = video_id

    # ---- 1. speech to text
    c1, c2 = st.columns(2)
    language = c1.selectbox(t("video.language"), SPEECH_LANGS, key="video_language",
                            format_func={"auto": t("video.lang_auto"), "ar": "العربية", "en": "English"}.get)
    model = c2.selectbox(t("video.model"), MODELS, key="video_model", help=t("video.model_help"))
    if st.button(t("video.transcribe_btn"), type="primary", key="video_transcribe"):
        clear_state(state)
        state["video_id"] = video_id
        try:
            with st.spinner(t("video.working")):
                state["video_segments"], state["video_gaps"] = _transcribe(data, model, language)
        except Exception as exc:                              # the type only, never the content
            st.error(_error_text(t, exc))
            return
    segments = state.get("video_segments")
    if segments is None:
        return
    if not segments:
        st.warning(t("video.no_speech"))
        return

    # ---- 2. review
    st.markdown(t("video.step_review"))
    st.caption(t("video.review_note"))
    with st.expander(t("video.play")):
        if voice:
            st.audio(data)
        else:
            st.video(data)
    if state.get("video_gaps"):
        st.warning(t("video.gaps", times=", ".join(
            f"{_clock(a)}-{_clock(b)}" for a, b in state["video_gaps"])))
    edited = st.data_editor(
        pd.DataFrame({"time": [_clock(s["start"]) for s in segments],
                      "text": [s["text"] for s in segments],
                      "check": ["⚠️" if s["low_confidence"] else "" for s in segments]}),
        hide_index=True, disabled=["time", "check"], key=f"video_edit_{video_id[:12]}",
        column_config={
            "time": st.column_config.TextColumn(t("video.col_time"), width="small"),
            "text": st.column_config.TextColumn(t("video.col_text"), width="large"),
            "check": st.column_config.TextColumn(t("video.col_check"), width="small"),
        })
    rows = list(zip([s["start"] for s in segments], edited["text"]))

    # ---- 3. mask
    if st.button(t("video.mask_btn"), type="primary", key="video_mask"):
        state["video_masked"] = {"rows": rows, **mask_rows(rows, protect)}
        state.pop("video_restored", None)
    masked = state.get("video_masked")
    if not masked:
        return
    if masked["rows"] != rows:                                # edited after masking: the result is old
        st.info(t("video.changed"))
        return
    if masked["status"] == "blocked":
        st.error(t("video.blocked", at=masked["at"], reason=masked["reason"]))
        return
    if masked["status"] == "empty":
        st.warning(t("video.no_speech"))
        return
    st.markdown(t("video.step_safe"))
    st.caption(t("video.masked_n", n=masked["count"]))
    st.code(masked["safe_text"], language=None, wrap_lines=True)

    # ---- 4. de-mask the reply
    st.markdown(t("video.step_reply"))
    reply = st.text_area(t("video.reply"), key="video_reply", height=120)
    if st.button(t("video.demask_btn"), key="video_demask"):
        try:
            state["video_restored"] = restore(reply)
        except KeyError:
            state.pop("video_restored", None)
            st.error(t("video.session_closed"))
    if state.get("video_restored"):
        st.markdown(t("video.restored"))
        st.text(state["video_restored"])
