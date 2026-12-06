from __future__ import annotations

import re
from typing import Any


def _clean(text: str) -> str:
    return re.sub(r"\s+", " ", text or "").strip()


def _quote(text: str, limit: int = 260) -> str:
    clean = _clean(text)
    sentences = re.split(r"(?<=[.!?…])\s+", clean)
    quote = " ".join(sentences[:2]).strip()
    if len(quote) > limit:
        quote = quote[: limit - 1].rsplit(" ", 1)[0] + "…"
    return quote


def make_social(title: str, text: str, language: str = "tr", score: dict[str, Any] | None = None) -> dict[str, str]:
    quote = _quote(text)
    title = _clean(title) or "Öne çıkan an"
    lang = (language or "tr").lower()[:2]

    if lang == "tr":
        x = f"{title}\n\n“{quote}”\n\n#Clipss #podcast"
        linkedin = (
            f"{title}\n\n"
            f"“{quote}”\n\n"
            "Uzun bir kaydın içinden, tek başına anlaşılan ve paylaşılabilir bir an. "
            "Klip Clipss ile altyazılandı."
        )
        newsletter = (
            f"Bu bölümden bir an: {title}\n\n"
            f"{quote}\n\n"
            "Kısa video, uzun konuşmanın özeti değil; en yoğun yerinden bir kesit."
        )
        quote_card = quote
    else:
        x = f"{title}\n\n“{quote}”\n\n#Clipss #podcast"
        linkedin = (
            f"{title}\n\n"
            f"“{quote}”\n\n"
            "A self-contained, shareable moment pulled from a longer recording. "
            "Captioned with Clipss."
        )
        newsletter = (
            f"From this episode: {title}\n\n"
            f"{quote}\n\n"
            "A short clip is not a summary. It is the densest moment of the conversation."
        )
        quote_card = quote

    return {
        "x": x,
        "linkedin": linkedin,
        "newsletter": newsletter,
        "quote": quote_card,
    }
