from __future__ import annotations

import json
import math
import re
import urllib.request
import wave
from pathlib import Path
from typing import Any

HOOK_WORDS = {
    "ama", "çünkü", "aslında", "bak", "şey", "kimse", "herkes", "sır", "gerçek",
    "inanılmaz", "şaşırtıcı", "yanlış", "hata", "neden", "nasıl", "sakın", "önemli",
    "bir", "tek", "hiç", "asla", "kesinlikle", "itiraf", "şaka", "komik",
}
VALUE_WORDS = {
    "öğrendim", "tavsiye", "hata", "sır", "para", "iş", "hayat", "değiştir",
    "neden", "nasıl", "yapma", "sakın", "önemli", "gerçek", "sonuç", "çözüm",
    "yöntem", "strateji", "deneyim", "ders", "fark", "zaman", "insan",
}
LAUGH_RE = re.compile(r"(ha\s*){3,}|haha|hehe|gülüş|kahkaha|komik|şaka|espri", re.IGNORECASE)
TERMINAL_RE = re.compile(r"[.!?…]['\"”’)]?$")
NUMBER_RE = re.compile(r"\d")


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


def tr_capitalize(text: str) -> str:
    if not text:
        return text
    first = text[0]
    if first == "i":
        first = "İ"
    elif first == "ı":
        first = "I"
    else:
        first = first.upper()
    return first + text[1:]


def _words_for_segment(segment: dict) -> list[dict]:
    words = segment.get("words") or []
    cleaned: list[dict] = []
    for word in words:
        token = str(word.get("word", "")).strip()
        if not token:
            continue
        cleaned.append(
            {
                "word": token,
                "start": float(word.get("start", segment.get("start", 0))),
                "end": float(word.get("end", segment.get("end", 0))),
            }
        )
    if cleaned:
        return cleaned

    # Fallback for older models that do not emit word timestamps.
    text = str(segment.get("text", "")).strip()
    tokens = [t for t in text.split() if t]
    if not tokens:
        return []
    start = float(segment.get("start", 0))
    end = float(segment.get("end", start + 1))
    step = max(0.12, (end - start) / max(1, len(tokens)))
    return [
        {"word": token, "start": start + i * step, "end": start + (i + 1) * step}
        for i, token in enumerate(tokens)
    ]


def energy_track(audio_path: Path, hop_seconds: float = 0.25) -> tuple[list[float], float]:
    try:
        import numpy as np
    except ImportError:  # pragma: no cover
        return [], hop_seconds

    try:
        with wave.open(str(audio_path), "rb") as wav:
            rate = wav.getframerate()
            frames = wav.readframes(wav.getnframes())
            sample_width = wav.getsampwidth()
            channels = wav.getnchannels()
        if sample_width != 2:
            return [], hop_seconds
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1)
        hop = max(1, int(rate * hop_seconds))
        usable = (len(samples) // hop) * hop
        if usable == 0:
            return [], hop_seconds
        frames_2d = samples[:usable].reshape(-1, hop)
        rms = np.sqrt(np.mean(frames_2d * frames_2d, axis=1) + 1e-9)
        return [float(v) for v in rms], hop_seconds
    except Exception:
        return [], hop_seconds


def _energy_stats(track: list[float], hop: float, start: float, end: float) -> tuple[float, float, float]:
    if not track:
        return 0.0, 0.0, 0.0
    first = max(0, int(start / hop))
    last = min(len(track), max(first + 1, int(end / hop)))
    if last <= first:
        return 0.0, 0.0, 0.0
    window = track[first:last]
    mean = sum(window) / len(window)
    peak = max(window)
    variance = sum((v - mean) ** 2 for v in window) / len(window)
    return mean, peak, math.sqrt(variance)


def _rank_percentiles(values: list[float]) -> list[float]:
    if not values:
        return []
    if len(values) == 1:
        return [0.6]
    order = sorted(range(len(values)), key=lambda i: values[i])
    ranks = [0.0] * len(values)
    for position, index in enumerate(order):
        ranks[index] = position / (len(values) - 1)
    return ranks


def make_candidates(segments: list[dict], total: float, min_duration: float, max_duration: float) -> list[dict]:
    """Build candidate clips that begin and end on natural speech boundaries.

    A clip that starts or stops in the middle of a sentence feels broken even
    when its words score well. Candidates are therefore anchored to sentence
    starts and sentence ends (or long pauses) whenever the transcript has
    punctuation. A word-stride fallback keeps unpunctuated transcripts usable;
    those candidates are marked so that selection strongly prefers complete
    sentences.
    """
    min_duration = max(8.0, float(min_duration))
    max_duration = max(min_duration + 4.0, float(max_duration))

    words: list[dict] = []
    for segment in sorted(segments, key=lambda s: float(s.get("start", 0))):
        for word in _words_for_segment(segment):
            token = str(word.get("word", "")).strip()
            if not token:
                continue
            start = max(0.0, min(total, float(word.get("start", 0))))
            end = max(start + 0.04, min(total, float(word.get("end", start + 0.2))))
            words.append(
                {
                    "word": token,
                    "start": start,
                    "end": end,
                    "terminal": bool(TERMINAL_RE.search(token)),
                }
            )

    if not words:
        return []

    def gap_after(index: int) -> float:
        if index + 1 >= len(words):
            return 0.0
        return max(0.0, float(words[index + 1]["start"]) - float(words[index]["end"]))

    def gap_before(index: int) -> float:
        if index <= 0:
            return 0.0
        return max(0.0, float(words[index]["start"]) - float(words[index - 1]["end"]))

    def is_spoken(index: int) -> bool:
        return bool(re.search(r"\w", str(words[index]["word"]), flags=re.UNICODE))

    def has_terminal(index: int) -> bool:
        return bool(TERMINAL_RE.search(str(words[index]["word"])))

    def has_soft_end(index: int) -> bool:
        return bool(re.search(r"[,;:]['\"”’)]?$", str(words[index]["word"])))

    # A terminal punctuation mark is the strongest sentence end. A long pause
    # also counts, because Whisper often skips punctuation on fast speech.
    # Pauses after a comma or semicolon need to be much longer: those are
    # usually breaths inside a thought, not the end of one.
    def is_sentence_end(index: int) -> bool:
        if has_terminal(index):
            return True
        gap = gap_after(index)
        if has_soft_end(index):
            return gap > 1.3
        return gap > 0.85

    def is_sentence_start(index: int) -> bool:
        if index == 0:
            return True
        if has_terminal(index - 1):
            return True
        gap = gap_before(index)
        if has_soft_end(index - 1):
            return gap > 1.3
        return gap > 0.7

    sentence_end = [is_sentence_end(index) for index in range(len(words))]
    sentence_start = [is_sentence_start(index) for index in range(len(words))]

    clean_starts = {
        index for index in range(len(words)) if sentence_start[index] and is_spoken(index)
    }
    # Dense fallback starts for transcripts without usable punctuation. They
    # are allowed, but never preferred over a real sentence start.
    fallback_starts = {
        index for index in range(0, len(words), 5) if is_spoken(index)
    }
    starts = sorted(clean_starts | fallback_starts)

    candidates: list[dict] = []
    seen: set[tuple[int, int]] = set()

    def add_candidate(start_index: int, end_index: int, clean_end: bool) -> None:
        start = float(words[start_index]["start"])
        end = float(words[end_index]["end"])
        if end - start < min_duration - 0.5:
            return
        # Small tail so the last consonant is not clipped, but never run into
        # the first word of the next sentence.
        tail = 0.16
        if end_index + 1 < len(words):
            tail = min(0.32, max(0.10, gap_after(end_index) * 0.5))
        end = min(total, end + tail)
        if end - start > max_duration + 1.2:
            return
        key = (int(round(start * 10)), int(round(end * 10)))
        if key in seen:
            return
        seen.add(key)
        bucket = words[start_index : end_index + 1]
        text = _join_words(bucket)
        if not text:
            return
        candidates.append(
            {
                "start": round(start, 2),
                "end": round(end, 2),
                "duration": round(end - start, 2),
                "text": text,
                "words": [dict(item) for item in bucket],
                "clean_start": start_index in clean_starts,
                "clean_end": clean_end,
            }
        )

    for start_index in starts:
        start = float(words[start_index]["start"])
        boundary_ends: list[int] = []
        fallback_end = start_index
        for index in range(start_index, len(words)):
            duration = float(words[index]["end"]) - start
            if duration > max_duration + 1.2:
                break
            fallback_end = index
            if duration >= min_duration and sentence_end[index]:
                boundary_ends.append(index)
                # A few endings per start are enough; selection picks the best
                # length and additional ones only add noise.
                if len(boundary_ends) >= 8:
                    break

        for end_index in boundary_ends:
            add_candidate(start_index, end_index, clean_end=True)

        # No sentence end fits the window: keep one hard-cut candidate so the
        # region is not silently dropped. It is flagged and ranked lower.
        if not boundary_ends and fallback_end > start_index:
            add_candidate(start_index, fallback_end, clean_end=False)

    if len(candidates) > 2000:
        # Keep the longest/cleanest candidates rather than an arbitrary slice.
        candidates.sort(
            key=lambda c: (bool(c.get("clean_start")) + bool(c.get("clean_end")), c["duration"]),
            reverse=True,
        )
        candidates = candidates[:2000]
    return candidates


def _score_text(candidate: dict, energy_percentile: float, dynamic_percentile: float) -> dict:
    text = re.sub(r"\s+", " ", str(candidate["text"])).strip()
    low = text.casefold()
    tokens = re.findall(r"[\wçğıöşü]+", low, flags=re.UNICODE)
    duration = max(1.0, float(candidate["end"]) - float(candidate["start"]))
    wps = len(tokens) / duration
    first = " ".join(tokens[:12])
    first_raw = " ".join(text.split()[:12])

    hook = 50.0
    hook += 5.0 * sum(1 for word in HOOK_WORDS if re.search(rf"(^|\s){re.escape(word)}(\s|$)", first))
    if "?" in first_raw:
        hook += 8
    if "!" in first_raw:
        hook += 4
    if NUMBER_RE.search(first_raw):
        hook += 5
    if "…" in first_raw:
        hook += 2
    hook += min(10.0, len(first) / 7.0)

    laughter = 1 if LAUGH_RE.search(low) else 0
    value = 50.0
    value += 4.0 * sum(1 for word in VALUE_WORDS if word in low)
    if NUMBER_RE.search(text):
        value += 6
    unique_ratio = len(set(tokens)) / max(1, len(tokens))
    value += min(14.0, unique_ratio * 18.0)
    if 35 <= len(tokens) <= 115:
        value += 6
    if laughter:
        value += 4
    value += energy_percentile * 8

    flow = 54.0
    if 20 <= duration <= 40:
        flow += 10
    elif 15 <= duration <= 48:
        flow += 4
    else:
        flow -= 6
    if 2.1 <= wps <= 4.8:
        flow += 7
    elif wps > 5.6:
        flow -= 6
    if TERMINAL_RE.search(text):
        flow += 7
    if text and text[0].isupper():
        flow += 3
    if candidate.get("clean_start"):
        hook += 3
        flow += 5
    else:
        # Starting mid-sentence is the main reason a clip feels "random".
        hook -= 7
        flow -= 10
    if candidate.get("clean_end"):
        flow += 8
    else:
        flow -= 16
    flow += energy_percentile * 7
    flow += dynamic_percentile * 6
    if laughter:
        flow += 5

    trend = 52.0 + energy_percentile * 18 + dynamic_percentile * 10
    if laughter:
        trend += 8
    if "?" in text or "!" in text:
        trend += 3

    hook = max(35.0, min(99.0, hook))
    flow = max(35.0, min(99.0, flow))
    value = max(35.0, min(99.0, value))
    trend = max(35.0, min(99.0, trend))
    overall = round(hook * 0.31 + flow * 0.24 + value * 0.28 + trend * 0.17)
    return {
        "overall": int(max(35, min(99, overall))),
        "hook": round(hook),
        "flow": round(flow),
        "value": round(value),
        "trend": round(trend),
        "laughter": bool(laughter),
        "energy": round(energy_percentile * 100),
        "dynamic": round(dynamic_percentile * 100),
    }


def score_candidates(candidates: list[dict], audio_path: Path | None) -> list[dict]:
    if not candidates:
        return []
    track, hop = energy_track(audio_path) if audio_path else ([], 0.25)
    means: list[float] = []
    peaks: list[float] = []
    dynamics: list[float] = []
    for candidate in candidates:
        mean, peak, dynamic = _energy_stats(track, hop, candidate["start"], candidate["end"])
        means.append(mean)
        peaks.append(peak)
        dynamics.append(dynamic)
    mean_pct = _rank_percentiles(means)
    dyn_pct = _rank_percentiles(dynamics)
    peak_pct = _rank_percentiles(peaks)

    for i, candidate in enumerate(candidates):
        blended_energy = mean_pct[i] * 0.55 + peak_pct[i] * 0.45 if track else 0.5
        candidate["score"] = _score_text(candidate, blended_energy, dyn_pct[i] if track else 0.5)
        candidate["energy_raw"] = means[i]
    return candidates


def make_title(text: str, language: str = "tr") -> str:
    clean = re.sub(r"\s+", " ", text).strip().strip("“”\"'")
    clean = re.sub(r"^[-–—•\s]+", "", clean)
    # "Number 2." and "So," are fine in speech but poor as a clip title.
    clean = re.sub(
        r"^(?:number\s+(?:\d+|one|two|three|four|five|six|seven|eight|nine|ten)[.:)]?\s+)+",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    clean = re.sub(
        r"^(?:so|and|but|well|okay|ok|right|now|you know)[,:\s]+",
        "",
        clean,
        flags=re.IGNORECASE,
    )
    sentences = re.split(r"(?<=[.!?…])\s+", clean)
    base = sentences[0] if sentences else clean
    words = base.split()
    if len(words) < 3 and len(sentences) > 1:
        words = (base + " " + sentences[1]).split()
    if len(words) > 11:
        title = " ".join(words[:10]).strip(" ,.;:!?…") + "…"
    else:
        title = " ".join(words).strip(" ,.;:!?…")
    if len(title) > 74:
        title = title[:73].rsplit(" ", 1)[0] + "…"
    if not title:
        title = "Öne çıkan an"
    if str(language or "").lower().startswith("tr"):
        return tr_capitalize(title)
    return title[:1].upper() + title[1:]


def make_reason(score: dict) -> str:
    pieces: list[str] = []
    if score["hook"] >= 80:
        pieces.append("açılışı güçlü bir kancayla başlıyor")
    if score["flow"] >= 80:
        pieces.append("kendi başına anlaşılan bir akışı var")
    if score["value"] >= 82:
        pieces.append("paylaşılabilir net bir fikir içeriyor")
    if score.get("laughter"):
        pieces.append("doğal bir kahkaha anı yakalıyor")
    if score.get("energy", 0) >= 75:
        pieces.append("konuşma enerjisi yüksek")
    if not pieces:
        pieces.append("tamamlanmış cümleler ve dengeli bir anlatım içeriyor")
    return ", ".join(pieces[:3]).capitalize() + "."


def _similar(a: str, b: str) -> bool:
    a_words = set(re.findall(r"\w+", a.lower()))
    b_words = set(re.findall(r"\w+", b.lower()))
    if not a_words or not b_words:
        return False
    return len(a_words & b_words) / len(a_words | b_words) > 0.9


def select_candidates(candidates: list[dict], count: int) -> list[dict]:
    """Pick a temporal set, preferring clips that are complete sentences.

    Content scores are heuristic, so a strong-sounding fragment can outrank a
    slightly calmer complete thought. The tiered pools make sentence alignment
    the first rule and content quality the second: partial clips are only used
    to fill the requested count when the transcript does not offer enough
    complete sentences.
    """

    def overlap(candidate: dict, existing: dict) -> bool:
        # Adjacent clips are fine; only actual (or almost actual) overlap is
        # rejected. A 1.5 s guard used to throw away a complete sentence when
        # the next clip started right after it.
        return (
            candidate["start"] < existing["end"] + 0.25
            and candidate["end"] > existing["start"] - 0.25
        )

    def take(pool: list[dict], chosen: list[dict]) -> None:
        ranked = sorted(
            pool,
            key=lambda c: (c["score"]["overall"], c["score"]["energy"]),
            reverse=True,
        )
        for candidate in ranked:
            if len(chosen) >= count:
                return
            if any(_similar(candidate["text"], existing["text"]) for existing in chosen):
                continue
            if any(overlap(candidate, existing) for existing in chosen):
                continue
            chosen.append(candidate)

    chosen: list[dict] = []
    complete = [c for c in candidates if c.get("clean_start") and c.get("clean_end")]
    ending_clean = [c for c in candidates if c.get("clean_end") and not c.get("clean_start")]
    starting_clean = [c for c in candidates if c.get("clean_start") and not c.get("clean_end")]
    fragments = [c for c in candidates if not c.get("clean_start") and not c.get("clean_end")]

    for pool in (complete, ending_clean, starting_clean, fragments):
        take(pool, chosen)
        if len(chosen) >= count:
            break

    return sorted(chosen, key=lambda c: c["start"])


def _llm_rerank(
    candidates: list[dict],
    count: int,
    api_key: str,
    model: str,
    log_fn,
) -> tuple[list[dict] | None, dict[str, int]]:
    if not api_key:
        return None, {}
    ranked = sorted(candidates, key=lambda c: c["score"]["overall"], reverse=True)[:36]
    payload_candidates = [
        {
            "index": index,
            "start": round(candidate["start"], 1),
            "end": round(candidate["end"], 1),
            "score": candidate["score"]["overall"],
            "text": candidate["text"][:700],
        }
        for index, candidate in enumerate(ranked)
    ]
    system = (
        "Sen deneyimli bir kısa video editörüsün. Verilen transkript adaylarından, "
        "kendi başına anlaşılan, ilk saniyede merak uyandıran, kaydedilip paylaşılabilir "
        "klipler seçiyorsun. Aynı konuşmanın tekrarını seçme. Başlıklar Türkçe, 8 kelimeyi "
        "geçmesin. Sadece geçerli JSON döndür."
    )
    user = json.dumps(
        {
            "istenen_klip": count,
            "adaylar": payload_candidates,
            "format": {"clips": [{"index": 0, "title": "kısa başlık", "reason": "tek cümle gerekçe"}]},
        },
        ensure_ascii=False,
    )
    request = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(
            {
                "model": model,
                "temperature": 0.2,
                "max_tokens": 1600,
                "response_format": {"type": "json_object"},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            }
        ).encode("utf-8"),
        headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            body = json.loads(response.read().decode("utf-8"))
        content = body["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        requested = parsed.get("clips", [])
        selected: list[dict] = []
        used: set[int] = set()
        for item in requested:
            try:
                index = int(item["index"])
            except (KeyError, TypeError, ValueError):
                continue
            if index in used or index < 0 or index >= len(ranked):
                continue
            used.add(index)
            candidate = dict(ranked[index])
            title = str(item.get("title", "")).strip()
            reason = str(item.get("reason", "")).strip()
            if title:
                candidate["title"] = title[:76]
            if reason:
                candidate["reason"] = reason[:180]
            selected.append(candidate)
            if len(selected) >= count:
                break
        usage = {
            "prompt_tokens": int(body.get("usage", {}).get("prompt_tokens", 0)),
            "completion_tokens": int(body.get("usage", {}).get("completion_tokens", 0)),
        }
        return selected or None, usage
    except Exception as exc:  # noqa: BLE001
        log_fn(f"LLM sıralaması devre dışı, yerel skorlar kullanılıyor: {exc}", "warning")
        return None, {}


def choose_highlights(
    segments: list[dict],
    total: float,
    *,
    count: int,
    min_duration: float,
    max_duration: float,
    audio_path: Path | None,
    api_key: str = "",
    model: str = "gpt-4o-mini",
    language: str = "tr",
    log_fn=lambda message, level="info": None,
) -> tuple[list[dict], dict[str, Any]]:
    candidates = make_candidates(segments, total, min_duration, max_duration)
    if not candidates:
        return [], {"mode": "none", "candidates": 0}
    score_candidates(candidates, audio_path)

    selected: list[dict] | None = None
    usage: dict[str, int] = {}
    mode = "heuristic"
    if api_key:
        selected, usage = _llm_rerank(candidates, count, api_key, model, log_fn)
        if selected:
            mode = "llm+heuristic"
            # LLM picks may overlap; keep a clean, temporal set.
            selected = select_candidates(selected, count)

    if not selected:
        selected = select_candidates(candidates, count)

    for candidate in selected:
        candidate.setdefault("title", make_title(candidate["text"], language))
        candidate.setdefault("reason", make_reason(candidate["score"]))
        candidate["reason"] = candidate.get("reason") or make_reason(candidate["score"])

    usage_total = usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0)
    return selected, {
        "mode": mode,
        "candidates": len(candidates),
        "selected": len(selected),
        "llm_tokens": usage_total,
        "llm_prompt_tokens": usage.get("prompt_tokens", 0),
        "llm_completion_tokens": usage.get("completion_tokens", 0),
    }
