"""Yerel altyazı çevirisi.

NLLB-200-distilled-600M (int8 / CTranslate2) kullanır. Model ilk istekte
Hugging Face'ten indirilir (~620 MB), sonrasında tamamen çevrimdışı çalışır.
Ek ücretli API yoktur.
"""

from __future__ import annotations

import logging
import re
import threading
from pathlib import Path
from typing import Any, Callable

from .config import settings

log = logging.getLogger("clipss.translate")

MODEL_REPO = "JustFrederik/nllb-200-distilled-600M-ct2-int8"
MODEL_FILES = ("model.bin", "config.json", "tokenizer.json", "shared_vocabulary.txt")

# ISO 639-1 -> NLLB (FLORES-200) dil kodu
NLLB_CODES: dict[str, str] = {
    "tr": "tur_Latn",
    "en": "eng_Latn",
    "de": "deu_Latn",
    "fr": "fra_Latn",
    "es": "spa_Latn",
    "it": "ita_Latn",
    "pt": "por_Latn",
    "nl": "nld_Latn",
    "pl": "pol_Latn",
    "ru": "rus_Cyrl",
    "uk": "ukr_Cyrl",
    "ar": "arb_Arab",
    "fa": "pes_Arab",
    "hi": "hin_Deva",
    "bn": "ben_Beng",
    "ur": "urd_Arab",
    "id": "ind_Latn",
    "ms": "zsm_Latn",
    "vi": "vie_Latn",
    "th": "tha_Thai",
    "ja": "jpn_Jpan",
    "ko": "kor_Hang",
    "zh": "zho_Hans",
    "he": "heb_Hebr",
    "el": "ell_Grek",
    "cs": "ces_Latn",
    "sk": "slk_Latn",
    "hu": "hun_Latn",
    "ro": "ron_Latn",
    "bg": "bul_Cyrl",
    "hr": "hrv_Latn",
    "sr": "srp_Cyrl",
    "sv": "swe_Latn",
    "da": "dan_Latn",
    "fi": "fin_Latn",
    "no": "nob_Latn",
    "az": "azj_Latn",
    "kk": "kaz_Cyrl",
    "sw": "swh_Latn",
}

LANGUAGE_LABELS = {
    "tr": "Türkçe",
    "en": "İngilizce",
    "de": "Almanca",
    "fr": "Fransızca",
    "es": "İspanyolca",
    "it": "İtalyanca",
    "pt": "Portekizce",
    "nl": "Felemenkçe",
    "pl": "Lehçe",
    "ru": "Rusça",
    "uk": "Ukraynaca",
    "ar": "Arapça",
    "fa": "Farsça",
    "hi": "Hintçe",
    "bn": "Bengalce",
    "ur": "Urduca",
    "id": "Endonezce",
    "ms": "Malayca",
    "vi": "Vietnamca",
    "th": "Tayca",
    "ja": "Japonca",
    "ko": "Korece",
    "zh": "Çince",
    "he": "İbranice",
    "el": "Yunanca",
    "cs": "Çekçe",
    "sk": "Slovakça",
    "hu": "Macarca",
    "ro": "Rumence",
    "bg": "Bulgarca",
    "hr": "Hırvatça",
    "sr": "Sırpça",
    "sv": "İsveççe",
    "da": "Danca",
    "fi": "Fince",
    "no": "Norveççe",
    "az": "Azerice",
    "kk": "Kazakça",
    "sw": "Svahili",
}

_LANG_TOKEN = re.compile(r"^[a-z]{3}_[A-Z][a-z]{3}$")


class TranslationError(RuntimeError):
    pass


def language_name(code: str) -> str:
    return LANGUAGE_LABELS.get((code or "").lower()[:2], code or "?")


def is_supported(code: str) -> bool:
    return (code or "").lower()[:2] in NLLB_CODES


def _nllb(code: str) -> str:
    value = (code or "").lower()[:2]
    if value not in NLLB_CODES:
        raise TranslationError(
            f"'{code}' dili çeviri modelinde yok. Konuşma dilini elle seçmeyi deneyin."
        )
    return NLLB_CODES[value]


class _Engine:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.translator: Any = None
        self.tokenizer: Any = None
        self.vocab: list[str] = []
        self.vocab_index: dict[str, int] = {}
        self.model_dir: Path | None = None

    def ready(self) -> bool:
        return self.translator is not None

    def model_dir_for(self, repo: str) -> Path:
        slug = repo.rsplit("/", 1)[-1]
        return settings.models_dir / f"translate-{slug}"

    def _prepare(self, target_dir: Path, tokenizer: Any, log_fn: Callable[[str], None] | None) -> Path:
        """CTranslate2 kopyası hazırlar.

        Bazı NLLB CT2 paketlerindeki `shared_vocabulary.txt` bozuk olabiliyor
        (dil token'ları kaymış). Sözlüğü tokenizer'dan yeniden üretip model.bin'i
        bağlayan temiz bir klasör kullanırız.
        """
        prepared = target_dir / "ct2"
        model_link = prepared / "model.bin"
        vocab_file = prepared / "shared_vocabulary.txt"
        if model_link.exists() and vocab_file.exists():
            try:
                raw = vocab_file.read_text(encoding="utf-8")
                # \x85 gibi karakterler yüzünden splitlines() kullanmayın.
                if raw.count("\n") == tokenizer.get_vocab_size():
                    return prepared
            except OSError:
                pass

        prepared.mkdir(parents=True, exist_ok=True)
        tokens = []
        for index in range(tokenizer.get_vocab_size()):
            token = tokenizer.id_to_token(index)
            tokens.append(token if token else f"<unused{index}>")
        vocab_file.write_text("\n".join(tokens) + "\n", encoding="utf-8")

        source_model = target_dir / "model.bin"
        if not model_link.exists():
            try:
                model_link.unlink(missing_ok=True)
                model_link.hardlink_to(source_model)
            except OSError:
                import shutil

                shutil.copyfile(source_model, model_link)

        config_src = target_dir / "config.json"
        config_dst = prepared / "config.json"
        if config_src.exists():
            import shutil

            shutil.copyfile(config_src, config_dst)
        if log_fn:
            log_fn("Çeviri sözlüğü düzeltildi.")
        return prepared

    def load(self, log_fn: Callable[[str], None] | None = None) -> None:
        if self.ready():
            return
        with self.lock:
            if self.ready():
                return
            repo = (settings.translate_model or MODEL_REPO).strip() or MODEL_REPO
            target_dir = self.model_dir_for(repo)
            try:
                from huggingface_hub import hf_hub_download
            except ImportError as exc:  # pragma: no cover
                raise TranslationError(
                    "Çeviri için huggingface_hub gerekli. `pip install -r backend/requirements.txt` çalıştırın."
                ) from exc

            missing = [name for name in MODEL_FILES if not (target_dir / name).exists()]
            if missing:
                if log_fn:
                    log_fn(
                        "Çeviri modeli indiriliyor (NLLB-200, yaklaşık 620 MB, sadece ilk sefer)…"
                    )
                try:
                    for name in missing:
                        hf_hub_download(repo_id=repo, filename=name, local_dir=str(target_dir))
                except Exception as exc:  # noqa: BLE001
                    raise TranslationError(
                        "Çeviri modeli indirilemedi. İnternet bağlantısını kontrol edin "
                        f"veya tekrar deneyin. Ayrıntı: {exc}"
                    ) from exc

            try:
                import ctranslate2
                from tokenizers import Tokenizer
            except ImportError as exc:  # pragma: no cover
                raise TranslationError(
                    "Çeviri bağımlılıkları eksik (`ctranslate2`, `tokenizers`). "
                    "`pip install -r backend/requirements.txt` çalıştırın."
                ) from exc

            try:
                if log_fn:
                    log_fn("Çeviri modeli belleğe alınıyor…")
                tokenizer = Tokenizer.from_file(str(target_dir / "tokenizer.json"))
                tokenizer.no_padding()
                tokenizer.no_truncation()
                model_dir = self._prepare(target_dir, tokenizer, log_fn)
                device = "cuda" if settings.device == "cuda" else "cpu"
                compute_type = "int8_float16" if device == "cuda" else "int8"
                translator = ctranslate2.Translator(
                    str(model_dir),
                    device=device,
                    compute_type=compute_type,
                    inter_threads=1,
                    intra_threads=max(1, settings.cpu_threads or 0),
                )
                tokens = []
                for index in range(tokenizer.get_vocab_size()):
                    token = tokenizer.id_to_token(index)
                    tokens.append(token if token else f"<unused{index}>")
            except Exception as exc:  # noqa: BLE001
                raise TranslationError(f"Çeviri modeli yüklenemedi: {exc}") from exc

            self.translator = translator
            self.tokenizer = tokenizer
            self.vocab = tokens
            self.vocab_index = {token: index for index, token in enumerate(tokens)}
            self.model_dir = model_dir
            log.info("Çeviri modeli hazır: %s", repo)

    def translate(self, texts: list[str], source: str, target: str) -> list[str]:
        if not texts:
            return []
        self.load()
        src = _nllb(source)
        tgt = _nllb(target)
        if src == tgt:
            return list(texts)

        batch: list[list[str]] = []
        indexes: list[int] = []
        for index, text in enumerate(texts):
            clean = re.sub(r"\s+", " ", str(text or "")).strip()
            if not clean:
                continue
            ids = self.tokenizer.encode(clean, add_special_tokens=False).ids
            tokens = [self.vocab[i] for i in ids if 0 <= i < len(self.vocab)]
            if not tokens:
                continue
            tokens.append("</s>")
            batch.append(tokens)
            indexes.append(index)
        if not batch:
            return list(texts)

        results = self.translator.translate_batch(
            batch,
            target_prefix=[[tgt]] * len(batch),
            beam_size=4,
            num_hypotheses=1,
            max_decoding_length=320,
            repetition_penalty=1.05,
            no_repeat_ngram_size=3,
        )

        out = list(texts)
        for index, result in zip(indexes, results):
            translated = self._decode(result.hypotheses[0])
            if translated:
                out[index] = translated
        return out

    def _decode(self, tokens: list[str]) -> str:
        ids: list[int] = []
        for token in tokens:
            if not token or token in {"</s>", "<s>", "<pad>", "<unk>"}:
                continue
            if _LANG_TOKEN.match(token):
                continue
            value = self.vocab_index.get(token)
            if value is None:
                continue
            ids.append(value)
        if not ids:
            return ""
        text = self.tokenizer.decode(ids, skip_special_tokens=True)
        text = re.sub(r"\s+", " ", text).strip()
        # NLLB bazen noktalama sonrası boşluk üretmez ("nokta.Gerçekten").
        # Rakamları (3.14) bozmadan cümle sonu noktalamadan sonra boşluk ekle.
        text = re.sub(r"([.!?…:;])(?=[^\s\d.,!?…:;])", r"\1 ", text)
        return re.sub(r"\s+", " ", text).strip()


_ENGINE = _Engine()


def ensure_ready(log_fn: Callable[[str], None] | None = None) -> None:
    """Modeli (gerekirse indirerek) hazırlar; hata durumunda TranslationError fırlatır."""
    _ENGINE.load(log_fn)


def translate_texts(
    texts: list[str],
    source: str,
    target: str,
    *,
    log_fn: Callable[[str], None] | None = None,
) -> list[str]:
    _ENGINE.load(log_fn)
    return _ENGINE.translate(texts, source, target)


# --- Altyazı (cue) çevirisi -------------------------------------------------


def _sentence_groups(cues: list[dict[str, Any]]) -> list[list[int]]:
    """Cümle bütünlüğü için ardışık cue'ları gruplar (çeviri bağlamı için)."""
    groups: list[list[int]] = []
    current: list[int] = []
    for index, cue in enumerate(cues):
        current.append(index)
        text = str(cue.get("text", "")).strip()
        ends_sentence = bool(re.search(r"[.!?…][\"'’”)]?$", text))
        next_gap = 0.0
        if index + 1 < len(cues):
            next_gap = float(cues[index + 1].get("start", 0)) - float(cue.get("end", 0))
        long_enough = sum(len(cues[i].get("text", "")) for i in current) > 420
        if ends_sentence or next_gap > 0.8 or long_enough:
            groups.append(current)
            current = []
    if current:
        groups.append(current)
    return groups


def _split_translation(text: str, weights: list[int]) -> list[str]:
    tokens = [token for token in re.sub(r"\s+", " ", text).strip().split(" ") if token]
    if not tokens:
        return [""] * len(weights)
    if len(tokens) < len(weights):
        # Çeviri orijinalden kısa: ilk cue'lara birer kelime, kalanlar boş.
        return tokens + [""] * (len(weights) - len(tokens))

    total = float(sum(max(1, weight) for weight in weights))
    chunks: list[str] = []
    cursor = 0
    acc = 0.0
    for position, weight in enumerate(weights):
        acc += max(1, weight)
        if position == len(weights) - 1:
            end = len(tokens)
        else:
            end = int(round(acc / total * len(tokens)))
            remaining = len(weights) - position - 1
            end = max(cursor + 1, min(end, len(tokens) - remaining))
        chunks.append(" ".join(tokens[cursor:end]))
        cursor = end
    return chunks


def _retime(cue: dict[str, Any], text: str) -> dict[str, Any]:
    """Çevrilmiş metni cue aralığına oransal kelime zamanlarıyla yerleştirir."""
    start = float(cue.get("start", 0.0))
    end = float(cue.get("end", start + 1.0))
    duration = max(0.2, end - start)
    tokens = [token for token in str(text or "").split(" ") if token]
    if not tokens:
        return {**cue, "text": "", "words": []}

    weights = [max(1, len(re.sub(r"[^\w]", "", token)) or 1) for token in tokens]
    total = float(sum(weights))
    words: list[dict[str, Any]] = []
    acc = 0.0
    for token, weight in zip(tokens, weights):
        word_start = start + duration * (acc / total)
        acc += weight
        word_end = start + duration * (acc / total)
        words.append(
            {
                "word": token,
                "start": round(max(start, word_start), 3),
                "end": round(max(word_start + 0.05, word_end), 3),
            }
        )
    words[-1]["end"] = round(max(words[-1]["start"] + 0.05, end), 3)
    return {**cue, "text": " ".join(tokens), "words": words}


def translate_cues(
    cues: list[dict[str, Any]],
    source: str,
    target: str,
    *,
    log_fn: Callable[[str], None] | None = None,
) -> list[dict[str, Any]]:
    """Cue metinlerini cümle bağlamında çevirir, kelime zamanlarını korur."""
    if not cues:
        return []
    if (source or "").lower()[:2] == (target or "").lower()[:2]:
        return cues
    _ENGINE.load(log_fn)

    groups = _sentence_groups(cues)
    texts = [" ".join(str(cues[i].get("text", "")).strip() for i in group) for group in groups]
    translated = _ENGINE.translate(texts, source, target)

    result: list[dict[str, Any]] = []
    for group, text in zip(groups, translated):
        weights = [len(str(cues[i].get("text", ""))) for i in group]
        chunks = _split_translation(text, weights)
        for index, chunk in zip(group, chunks):
            if not chunk:
                continue
            result.append(_retime(cues[index], chunk))
    return result or list(cues)
