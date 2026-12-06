from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable

BASE_COLOR = "#F4F0E6"
INK_COLOR = "#0B0B0B"

BRAND_ACCENTS = {
    "northside": "#FF5E1F",
    "sunday": "#F6774A",
    "atelier": "#B5BDBB",
}

ASPECT_LAYOUT = {
    "9:16": {"w": 1080, "h": 1920, "chars": 18, "size": {"pop": 84, "boxed": 76, "clean": 74}, "margin_v": 250, "margin_x": 64},
    "16:9": {"w": 1920, "h": 1080, "chars": 40, "size": {"pop": 62, "boxed": 56, "clean": 54}, "margin_v": 64, "margin_x": 90},
    "1:1": {"w": 1080, "h": 1080, "chars": 26, "size": {"pop": 66, "boxed": 60, "clean": 58}, "margin_v": 86, "margin_x": 64},
}


def tr_upper(text: str) -> str:
    return text.replace("i", "İ").replace("ı", "I").upper()


def ass_color(hex_color: str) -> str:
    value = hex_color.lstrip("#")
    if len(value) != 6:
        value = "FFFFFF"
    rr, gg, bb = value[0:2], value[2:4], value[4:6]
    return f"&H00{bb}{gg}{rr}"


def ass_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    whole = int(secs)
    centis = int(round((secs - whole) * 100))
    if centis >= 100:
        whole += 1
        centis = 0
    if whole >= 60:
        minutes += 1
        whole -= 60
    return f"{int(hours):01d}:{int(minutes):02d}:{whole:02d}.{centis:02d}"


def srt_time(seconds: float) -> str:
    seconds = max(0.0, float(seconds))
    ms = int(round(seconds * 1000))
    hours, ms = divmod(ms, 3_600_000)
    minutes, ms = divmod(ms, 60_000)
    secs, ms = divmod(ms, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d},{ms:03d}"


def _esc(text: str) -> str:
    return (
        text.replace("\\", "\\\\")
        .replace("{", "")
        .replace("}", "")
        .replace("\n", " ")
        .strip()
    )


def _join_words(words: list[dict]) -> str:
    out = ""
    for word in words:
        token = str(word.get("word", "")).strip()
        if not token:
            continue
        if token in {".", ",", "!", "?", "…", ";", ":", "'", "’"} and out:
            out += token
        elif out:
            out += " " + token
        else:
            out = token
    return re.sub(r"\s+", " ", out).strip()


def build_cues(words: list[dict], aspect: str = "9:16", style: str = "pop") -> list[dict]:
    """Turn word timestamps into readable, short subtitle cues."""
    if not words:
        return []

    layout = ASPECT_LAYOUT.get(aspect, ASPECT_LAYOUT["9:16"])
    max_chars = int(layout["chars"])
    max_duration = 3.2 if style != "pop" else 2.9
    max_words = 5 if style != "pop" else 4

    clean: list[dict] = []
    for item in sorted(words, key=lambda w: float(w.get("start", 0))):
        token = str(item.get("word", "")).strip()
        if not token:
            continue
        start = max(0.0, float(item.get("start", 0)))
        end = max(start + 0.04, float(item.get("end", start + 0.2)))
        clean.append({"word": token, "start": start, "end": end})
    if not clean:
        return []

    cues: list[dict] = []
    current: list[dict] = []

    def flush() -> None:
        nonlocal current
        if current:
            text = _join_words(current)
            if text:
                cues.append(
                    {
                        "start": current[0]["start"],
                        "end": max(current[-1]["end"], current[0]["start"] + 0.2),
                        "words": current[:],
                        "text": text,
                    }
                )
        current = []

    for word in clean:
        if current:
            gap = word["start"] - current[-1]["end"]
            projected = len(_join_words(current + [word]))
            too_long = projected > max_chars
            too_many = len(current) + 1 > max_words
            too_slow = word["end"] - current[0]["start"] > max_duration
            sentence_break = bool(re.search(r"[.!?…]$", current[-1]["word"])) and len(current) >= 2
            if gap > 0.7 or too_long or too_many or too_slow or sentence_break:
                flush()
        current.append(word)
    flush()
    return cues


def _style_block(style: str, brand: str, aspect: str, font_pop: str, font_body: str) -> tuple[str, str, str, str]:
    layout = ASPECT_LAYOUT.get(aspect, ASPECT_LAYOUT["9:16"])
    accent = BRAND_ACCENTS.get(brand, BRAND_ACCENTS["northside"])
    base = ass_color(BASE_COLOR)
    ink = ass_color(INK_COLOR)
    accent_ass = ass_color(accent)
    size = layout["size"].get(style, layout["size"]["pop"])

    if style == "boxed":
        font = font_body
        border_style = 3
        outline = 10 if aspect == "9:16" else 8
        shadow = 0
        back = "&H33000000"
        bold = -1
    elif style == "clean":
        font = font_body
        border_style = 1
        outline = 3
        shadow = 1
        back = "&H80000000"
        bold = -1
    else:
        font = font_pop
        border_style = 1
        outline = 6 if aspect != "16:9" else 4
        shadow = 1
        back = "&H80000000"
        bold = 0

    style_line = (
        f"Style: Caption,{font},{size},&H00{base[4:]},&H00{base[4:]},&H00{ink[4:]},{back},"
        f"{bold},0,0,0,100,100,0,0,{border_style},{outline},{shadow},2,"
        f"{layout['margin_x']},{layout['margin_x']},{layout['margin_v']},1"
    )
    return style_line, base, accent_ass, font


def write_ass(
    cues: list[dict],
    path: Path,
    *,
    aspect: str = "9:16",
    style: str = "pop",
    brand: str = "northside",
    font_pop: str = "Archivo Black",
    font_body: str = "Manrope",
    language: str = "tr",
    subtitle_language: str = "auto",
) -> None:
    layout = ASPECT_LAYOUT.get(aspect, ASPECT_LAYOUT["9:16"])
    style_line, base, accent, _font = _style_block(style, brand, aspect, font_pop, font_body)
    uppercase = style == "pop"
    # Use subtitle_language for Turkish detection, fall back to language if auto
    effective_lang = subtitle_language if subtitle_language != "auto" else language
    turkish = str(effective_lang or "").lower().startswith("tr")
    events: list[str] = []

    for cue in cues:
        words = cue.get("words") or []
        if not words:
            continue
        for index, word in enumerate(words):
            start = float(word["start"])
            if index + 1 < len(words):
                end = max(start + 0.05, float(words[index + 1]["start"]))
            else:
                end = max(start + 0.12, float(cue["end"]) + 0.12)
            if end <= start:
                end = start + 0.08

            parts: list[str] = []
            for word_index, item in enumerate(words):
                token = _esc(str(item.get("word", "")))
                if uppercase:
                    token = tr_upper(token) if turkish else token.upper()
                if word_index == index:
                    parts.append(f"{{\\c{accent}}}{token}{{\\c{base}}}")
                else:
                    parts.append(token)
            text = " ".join(part for part in parts if part)
            if not text:
                continue
            events.append(
                f"Dialogue: 0,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,{text}"
            )

    if not events:
        events.append("Dialogue: 0,0:00:00.00,0:00:00.10,Caption,,0,0,0,, ")

    body = f"""[Script Info]
Title: Clipss
ScriptType: v4.00+
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709
PlayResX: {layout['w']}
PlayResY: {layout['h']}

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
{style_line}

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    path.write_text(body + "\n".join(events) + "\n", encoding="utf-8")


def write_srt(cues: Iterable[dict], path: Path) -> None:
    rows: list[str] = []
    for index, cue in enumerate(cues, start=1):
        rows.append(
            f"{index}\n{srt_time(cue['start'])} --> {srt_time(cue['end'])}\n{cue['text']}\n"
        )
    path.write_text("\n".join(rows) + ("\n" if rows else ""), encoding="utf-8")
