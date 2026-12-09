from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from .config import settings
from .state import manager
from .stdio import ensure_stdio
from . import translate

ensure_stdio()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s · %(message)s",
)
log = logging.getLogger("clipss.api")

app = FastAPI(title="Clipss Pro", version="1.1.0", docs_url="/api/docs", openapi_url="/api/openapi.json")

origins = [value.strip() for value in settings.cors_origins.split(",") if value.strip()]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins or ["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

ALLOWED_VIDEO_EXT = {
    ".mp4", ".mov", ".mkv", ".webm", ".m4v", ".avi", ".mpg", ".mpeg", ".ts", ".flv", ".wmv",
}
PLATFORM_HOSTS = {
    "youtube.com": "youtube", "youtu.be": "youtube",
    "tiktok.com": "tiktok",
    "instagram.com": "instagram",
    "twitter.com": "x", "x.com": "x",
    "facebook.com": "facebook", "fb.watch": "facebook",
    "linkedin.com": "linkedin",
    "threads.net": "threads",
    "vimeo.com": "vimeo",
    "twitch.tv": "twitch",
}
ASPECTS = {"9:16", "16:9", "1:1"}
STYLES = {"pop", "boxed", "clean", "none"}
BRANDS = {"northside", "sunday", "atelier"}
LAYOUTS = {"blur", "crop"}


def _detect_platform(url: str) -> str:
    host = urlparse(url).netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    for domain, name in PLATFORM_HOSTS.items():
        if host == domain or host.endswith("." + domain):
            return name
    return "link"


def _safe_name(name: str) -> str:
    base = Path(name or "video").name
    stem = re.sub(r"[^A-Za-z0-9._-]+", "-", base).strip("-.") or "video"
    if len(stem) > 80:
        stem = stem[-80:]
    return stem


def _capabilities() -> dict[str, Any]:
    def has(binary: str) -> bool:
        return shutil.which(binary) is not None

    try:
        import yt_dlp  # noqa: F401
        yt_dlp_ok = True
    except Exception:
        yt_dlp_ok = False

    try:
        import faster_whisper  # noqa: F401
        whisper_ok = True
    except Exception:
        whisper_ok = False

    return {
        "ffmpeg": has("ffmpeg"),
        "ffprobe": has("ffprobe"),
        "yt_dlp": yt_dlp_ok,
        "whisper": whisper_ok,
        "whisper_model": settings.whisper_model,
        "device": settings.device,
        "compute_type": settings.compute_type,
        "llm_rerank": bool(settings.openai_api_key),
        "max_upload_mb": settings.max_upload_mb,
        "max_duration_seconds": settings.max_duration_seconds,
        "max_clips": settings.max_clips,
        "default_clips": settings.default_clips,
    }


@app.get("/api/health")
def health() -> dict[str, Any]:
    caps = _capabilities()
    ready = caps["ffmpeg"] and caps["ffprobe"] and caps["whisper"]
    return {
        "ok": True,
        "ready": ready,
        "version": app.version,
        "capabilities": caps,
        "jobs": len(manager.jobs),
    }


@app.get("/api/config")
def config() -> dict[str, Any]:
    return {
        "defaults": {
            "clip_count": settings.default_clips,
            "min_duration": 15,
            "max_duration": 45,
            "aspect": "9:16",
            "subtitle_style": "pop",
            "brand": "northside",
            "layout": "blur",
            "language": "auto",
            "subtitle_language": "source",
        },
        "limits": {
            "max_clips": settings.max_clips,
            "max_upload_mb": settings.max_upload_mb,
            "max_duration_seconds": settings.max_duration_seconds,
        },
    }


def _parse_options(raw: str | None) -> dict[str, Any]:
    data: dict[str, Any] = {}
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                data = parsed
        except json.JSONDecodeError as exc:
            raise HTTPException(status_code=400, detail=f"Seçenekler geçersiz JSON: {exc}") from exc

    def clamp_int(key: str, default: int, low: int, high: int) -> int:
        try:
            value = int(data.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    def clamp_float(key: str, default: float, low: float, high: float) -> float:
        try:
            value = float(data.get(key, default))
        except (TypeError, ValueError):
            value = default
        return max(low, min(high, value))

    aspect = str(data.get("aspect", "9:16"))
    style = str(data.get("subtitle_style", "pop"))
    brand = str(data.get("brand", "northside"))
    layout = str(data.get("layout", "blur"))
    subtitle_language = str(data.get("subtitle_language", "source") or "source").strip().lower()[:12]
    if subtitle_language in {"", "source", "auto"}:
        subtitle_language = "source"
    elif not translate.is_supported(subtitle_language):
        subtitle_language = "source"

    return {
        "clip_count": clamp_int("clip_count", settings.default_clips, 1, settings.max_clips),
        "min_duration": clamp_float("min_duration", 15, 8, 90),
        "max_duration": clamp_float("max_duration", 45, 20, 120),
        "aspect": aspect if aspect in ASPECTS else "9:16",
        "subtitle_style": style if style in STYLES else "pop",
        "brand": brand if brand in BRANDS else "northside",
        "layout": layout if layout in LAYOUTS else "blur",
        "language": str(data.get("language", "auto"))[:12] or "auto",
        "subtitle_language": subtitle_language,
    }


@app.post("/api/jobs")
async def create_job(
    request: Request,
    file: UploadFile | None = File(default=None),
    url: str | None = Form(default=None),
    options: str | None = Form(default=None),
) -> dict[str, Any]:
    caps = _capabilities()
    if not (caps["ffmpeg"] and caps["ffprobe"]):
        raise HTTPException(status_code=503, detail="Sunucuda FFmpeg bulunamadı. Kurulum gerekli.")
    if not caps["whisper"]:
        raise HTTPException(status_code=503, detail="faster-whisper kurulu değil. `pip install faster-whisper`.")

    parsed_options = _parse_options(options)
    if parsed_options["max_duration"] < parsed_options["min_duration"] + 5:
        parsed_options["max_duration"] = parsed_options["min_duration"] + 5

    source_url = (url or "").strip()
    if file is not None and file.filename:
        suffix = Path(file.filename).suffix.lower()
        if suffix not in ALLOWED_VIDEO_EXT:
            raise HTTPException(
                status_code=400,
                detail="Desteklenmeyen dosya türü. MP4, MOV, MKV, WEBM, M4V yükleyin.",
            )

        job = manager.create(
            input_data={
                "type": "file",
                "filename": _safe_name(file.filename),
                "platform": "file",
                "bytes": 0,
            },
            options=parsed_options,
        )
        job_dir = manager.job_dir(job["id"])
        target = job_dir / "source" / f"upload{suffix or '.mp4'}"
        target.parent.mkdir(parents=True, exist_ok=True)
        limit_bytes = settings.max_upload_mb * 1024 * 1024
        written = 0
        try:
            with target.open("wb") as handle:
                while chunk := await file.read(1024 * 1024):
                    written += len(chunk)
                    if written > limit_bytes:
                        raise HTTPException(
                            status_code=413,
                            detail=f"Dosya çok büyük. En fazla {settings.max_upload_mb} MB.",
                        )
                    handle.write(chunk)
        except HTTPException:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise
        finally:
            await file.close()

        if written == 0:
            shutil.rmtree(job_dir, ignore_errors=True)
            raise HTTPException(status_code=400, detail="Yüklenen dosya boş.")

        manager.update(
            job,
            input={**job["input"], "path": str(target), "bytes": written},
            status="queued",
        )
        manager.log(job, f"Dosya yüklendi: {job['input']['filename']} · {written / 1024 / 1024:.1f} MB")
        manager.submit(job)
        return manager.public(job)

    if not source_url:
        raise HTTPException(status_code=400, detail="Bir video bağlantısı yapıştır ya da dosya yükle.")
    if not source_url.lower().startswith(("http://", "https://")):
        raise HTTPException(status_code=400, detail="Bağlantı http:// veya https:// ile başlamalı.")
    if not caps["yt_dlp"]:
        raise HTTPException(status_code=503, detail="yt-dlp kurulu değil. `pip install yt-dlp`.")

    job = manager.create(
        input_data={
            "type": "url",
            "url": source_url,
            "platform": _detect_platform(source_url),
            "filename": None,
            "bytes": 0,
        },
        options=parsed_options,
    )
    manager.log(job, f"Bağlantı alındı: {source_url}")
    manager.submit(job)
    return manager.public(job)


@app.get("/api/jobs")
def list_jobs(limit: int = 20) -> dict[str, Any]:
    limit = max(1, min(100, limit))
    jobs = sorted(manager.jobs.values(), key=lambda job: job.get("created_at", ""), reverse=True)[:limit]
    return {"jobs": [manager.public(job) for job in jobs]}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İş bulunamadı.")
    return manager.public(job)


@app.post("/api/jobs/{job_id}/cancel")
def cancel_job(job_id: str) -> dict[str, Any]:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İş bulunamadı.")
    if job["status"] in {"completed", "failed", "cancelled"}:
        return manager.public(job)
    manager.request_cancel(job)
    return manager.public(job)


def _job_file(job_id: str, *parts: str) -> Path:
    job = manager.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="İş bulunamadı.")
    base = manager.job_dir(job_id).resolve()
    target = base.joinpath(*parts).resolve()
    if base not in target.parents and target != base:
        raise HTTPException(status_code=400, detail="Geçersiz yol.")
    if not target.exists() or not target.is_file():
        raise HTTPException(status_code=404, detail="Dosya bulunamadı.")
    return target


@app.get("/api/jobs/{job_id}/clips/{filename}")
def clip_video(job_id: str, filename: str) -> FileResponse:
    path = _job_file(job_id, "clips", filename)
    return FileResponse(path, media_type="video/mp4", filename=path.name)


@app.get("/api/jobs/{job_id}/thumbs/{filename}")
def clip_thumb(job_id: str, filename: str) -> FileResponse:
    path = _job_file(job_id, "clips", filename)
    return FileResponse(path, media_type="image/jpeg")


@app.get("/api/jobs/{job_id}/subtitles/{filename}")
def clip_subtitle(job_id: str, filename: str) -> FileResponse:
    path = _job_file(job_id, "clips", filename)
    return FileResponse(path, media_type="text/plain; charset=utf-8", filename=path.name)


@app.get("/api/jobs/{job_id}/transcript")
def job_transcript(job_id: str) -> FileResponse:
    path = _job_file(job_id, "transcript.txt")
    return FileResponse(path, media_type="text/plain; charset=utf-8", filename=f"clipss-{job_id}-transcript.txt")


@app.get("/api/jobs/{job_id}/download")
def job_download(job_id: str) -> FileResponse:
    path = _job_file(job_id, "exports", "clipss.zip")
    return FileResponse(path, media_type="application/zip", filename=f"clips-{job_id}.zip")


@app.post("/api/analyze")
async def sync_analyze(
    file: UploadFile = File(...),
    options: str | None = Form(default=None),
) -> JSONResponse:
    """Blocking convenience endpoint: upload, wait for completion, return result.

    Intended for scripts and tests; the UI uses the job endpoints.
    """
    job = await create_job(request=None, file=file, url=None, options=options)  # type: ignore[arg-type]
    job_id = job["id"]
    deadline = time.time() + 3600
    while time.time() < deadline:
        current = manager.get(job_id)
        if current and current["status"] in {"completed", "failed", "cancelled"}:
            payload = manager.public(current)
            if current["status"] != "completed":
                return JSONResponse(status_code=500, content=payload)
            return JSONResponse(content=payload)
        time.sleep(1.0)
    raise HTTPException(status_code=504, detail="Analiz zaman aşımına uğradı.")


@app.get("/")
def index() -> FileResponse:
    target = settings.frontend_dir / "index.html"
    if not target.exists():
        raise HTTPException(status_code=500, detail="Arayüz dosyaları bulunamadı.")
    return FileResponse(target, media_type="text/html; charset=utf-8")


app.mount("/assets", StaticFiles(directory=str(settings.frontend_dir / "assets")), name="assets")


@app.on_event("shutdown")
def _shutdown() -> None:
    manager.shutdown()


if __name__ == "__main__":  # pragma: no cover
    import uvicorn

    uvicorn.run(
        "app.main:app",
        host=os.getenv("CLIPSS_HOST", "127.0.0.1"),
        port=int(os.getenv("CLIPSS_PORT", "8000")),
        reload=False,
    )
