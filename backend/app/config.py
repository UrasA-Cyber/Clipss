from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


BASE_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]


def _load_dotenv() -> None:
    """Minimal .env loader (no extra dependency)."""
    path = BASE_DIR / ".env"
    if not path.exists():
        return
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip("'\"")
        if key and key not in os.environ:
            os.environ[key] = value


def _env(name: str, default: str) -> str:
    value = os.getenv(name)
    return default if value is None or value.strip() == "" else value.strip()


def _int(name: str, default: int) -> int:
    try:
        return int(_env(name, str(default)))
    except ValueError:
        return default


def _float(name: str, default: float) -> float:
    try:
        return float(_env(name, str(default)))
    except ValueError:
        return default


def _bool(name: str, default: bool) -> bool:
    return _env(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    base_dir: Path
    storage_dir: Path
    jobs_dir: Path
    models_dir: Path
    frontend_dir: Path
    fonts_dir: Path

    whisper_model: str
    device: str
    compute_type: str
    cpu_threads: int

    max_clips: int
    default_clips: int
    max_upload_mb: int
    max_duration_seconds: int
    max_workers: int

    render_preset: str
    render_crf: int
    output_scale: float
    keep_source: bool

    cookies_file: str
    openai_api_key: str
    openai_model: str
    translate_model: str
    server_cost_per_hour_usd: float

    cors_origins: str

    @property
    def font_pop(self) -> str:
        return "Archivo Black"

    @property
    def font_body(self) -> str:
        return "Manrope"

    def fonts_dir_or_none(self) -> Path | None:
        return self.fonts_dir if self.fonts_dir.exists() else None


def load_settings() -> Settings:
    _load_dotenv()
    raw_storage = Path(_env("CLIPSS_STORAGE", str(BASE_DIR / "storage"))).expanduser()
    if not raw_storage.is_absolute():
        raw_storage = BASE_DIR / raw_storage
    storage = raw_storage.resolve()
    return Settings(
        base_dir=BASE_DIR,
        storage_dir=storage,
        jobs_dir=storage / "jobs",
        models_dir=storage / "models",
        frontend_dir=Path(_env("CLIPSS_FRONTEND", str(BASE_DIR / "frontend"))).resolve(),
        fonts_dir=Path(_env("CLIPSS_FONTS", str(BACKEND_DIR / "assets" / "fonts"))).resolve(),
        whisper_model=_env("CLIPSS_WHISPER_MODEL", "small"),
        device=_env("CLIPSS_DEVICE", "cpu"),
        compute_type=_env("CLIPSS_COMPUTE_TYPE", "int8"),
        cpu_threads=_int("CLIPSS_CPU_THREADS", 0),
        max_clips=_int("CLIPSS_MAX_CLIPS", 15),
        default_clips=_int("CLIPSS_DEFAULT_CLIPS", 12),
        max_upload_mb=_int("CLIPSS_MAX_UPLOAD_MB", 2048),
        max_duration_seconds=_int("CLIPSS_MAX_DURATION_SECONDS", 10800),
        max_workers=_int("CLIPSS_MAX_WORKERS", 1),
        render_preset=_env("CLIPSS_RENDER_PRESET", "veryfast"),
        render_crf=_int("CLIPSS_RENDER_CRF", 21),
        output_scale=_float("CLIPSS_OUTPUT_SCALE", 1.0),
        keep_source=_bool("CLIPSS_KEEP_SOURCE", False),
        cookies_file=_env("CLIPSS_COOKIES_FILE", ""),
        openai_api_key=_env("CLIPSS_OPENAI_API_KEY", ""),
        openai_model=_env("CLIPSS_OPENAI_MODEL", "gpt-4o-mini"),
        translate_model=_env("CLIPSS_TRANSLATE_MODEL", "JustFrederik/nllb-200-distilled-600M-ct2-int8"),
        server_cost_per_hour_usd=_float("CLIPSS_SERVER_COST_PER_HOUR_USD", 0.24),
        cors_origins=_env("CLIPSS_CORS_ORIGINS", "*"),
    )


settings = load_settings()
settings.storage_dir.mkdir(parents=True, exist_ok=True)
settings.jobs_dir.mkdir(parents=True, exist_ok=True)
settings.models_dir.mkdir(parents=True, exist_ok=True)
