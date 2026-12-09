from __future__ import annotations

import contextlib
import json
import logging
import math
import re
import shutil
import subprocess
import time
import zipfile
from pathlib import Path
from typing import Any

from . import highlights, social as social_module, subtitles, translate
from .config import settings
from .state import manager


log = logging.getLogger("clipss.pipeline")


class PipelineError(RuntimeError):
    pass


class Cancelled(RuntimeError):
    pass


_MODEL_CACHE: dict[str, Any] = {}


def _check_cancel(job: dict[str, Any]) -> None:
    if manager.cancelled(job):
        raise Cancelled()


def _progress(
    job: dict[str, Any],
    progress: float,
    stage: str,
    message: str,
    *,
    eta: bool = True,
) -> None:
    progress = max(0, min(100, round(float(progress))))
    metrics = job.setdefault("metrics", {})
    started = float(metrics.get("started_ts", time.time()))
    eta_seconds = None
    if eta and 2 < progress < 100:
        elapsed = max(0.1, time.time() - started)
        eta_seconds = int(elapsed * (100 - progress) / progress)
        eta_seconds = max(5, min(eta_seconds, 4 * 3600))
    manager.update(
        job,
        progress=progress,
        stage=stage,
        message=message,
        eta_seconds=eta_seconds,
    )


def _run(cmd: list[str], *, cwd: Path | None = None, timeout: int = 1800) -> str:
    result = subprocess.run(
        cmd,
        cwd=str(cwd) if cwd else None,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout or "Bilinmeyen ffmpeg hatası").strip()
        raise PipelineError(detail[-1800:])
    return result.stdout


def _probe(path: Path) -> dict[str, Any]:
    result = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-print_format",
            "json",
            "-show_format",
            "-show_streams",
            str(path),
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=120,
    )
    if result.returncode != 0:
        raise PipelineError("Video okunamadı. Dosya bozuk olabilir veya desteklenmeyen bir codec kullanıyor.")
    data = json.loads(result.stdout)
    streams = data.get("streams", [])
    video = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not video:
        raise PipelineError("Bu dosyada video akışı bulunamadı. Lütfen bir video dosyası yükleyin.")
    if not audio:
        raise PipelineError("Bu dosyada ses akışı bulunamadı. Altyazı ve klip üretimi için konuşma gerekli.")
    duration = float(data.get("format", {}).get("duration") or video.get("duration") or 0)
    if duration <= 0:
        raise PipelineError("Video süresi okunamadı.")
    return {
        "duration": duration,
        "width": int(video.get("width") or 0),
        "height": int(video.get("height") or 0),
        "fps": video.get("r_frame_rate", ""),
        "video_codec": video.get("codec_name", ""),
        "audio_codec": audio.get("codec_name", ""),
    }


def _download(url: str, job: dict[str, Any], target_dir: Path) -> Path:
    try:
        import yt_dlp
    except ImportError as exc:  # pragma: no cover
        raise PipelineError("yt-dlp kurulu değil. Sunucuda `pip install yt-dlp` çalıştırın.") from exc

    target_dir.mkdir(parents=True, exist_ok=True)
    last_update = [0.0]

    def hook(data: dict[str, Any]) -> None:
        if data.get("status") != "downloading":
            return
        now = time.time()
        if now - last_update[0] < 1.0:
            return
        last_update[0] = now
        total = data.get("total_bytes") or data.get("total_bytes_estimate") or 0
        downloaded = data.get("downloaded_bytes") or 0
        if total:
            percent = max(0, min(100, downloaded * 100 / total))
            _progress(job, 3 + percent * 0.11, "download", f"Video indiriliyor · %{percent:.0f}", eta=False)
        else:
            _progress(job, 7, "download", "Video indiriliyor…", eta=False)

    options: dict[str, Any] = {
        "outtmpl": str(target_dir / "source.%(ext)s"),
        "format": "bv*[height<=1080]+ba/b[height<=1080]/b",
        "merge_output_format": "mp4",
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "retries": 3,
        "fragment_retries": 3,
        "socket_timeout": 30,
        "progress_hooks": [hook],
        "overwrites": True,
    }
    if settings.cookies_file:
        cookie_path = Path(settings.cookies_file).expanduser()
        if cookie_path.exists():
            options["cookiefile"] = str(cookie_path)

    _progress(job, 3, "download", "Bağlantı çözümleniyor…", eta=False)
    # yt-dlp writes to sys.stdout/stderr even in quiet mode. When the server was
    # launched from a terminal that later closed, those writes raise
    # OSError(EIO) and kill the download. Send the chatter to a real file.
    download_log = target_dir.parent / "download.log"
    try:
        with open(download_log, "a", encoding="utf-8", errors="replace") as stream:
            with contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                with yt_dlp.YoutubeDL(options) as ydl:
                    ydl.download([url])
    except Exception as exc:  # noqa: BLE001
        message = str(exc)
        if "Sign in" in message or "login" in message.lower() or "cookies" in message.lower():
            raise PipelineError(
                "Bu bağlantı için oturum/çerez gerekiyor. Sunucuda CLIPSS_COOKIES_FILE ayarlayın "
                "veya videoyu dosya olarak yükleyin."
            ) from exc
        raise PipelineError(
            "Video bağlantıdan alınamadı. Bağlantı herkese açık mı? Alternatif olarak dosya yükleyin. "
            f"Teknik ayrıntı: {message[-500:]}"
        ) from exc

    candidates = [
        path
        for path in target_dir.glob("source.*")
        if path.suffix.lower() in {".mp4", ".mkv", ".webm", ".mov", ".m4v"}
    ]
    if not candidates:
        raise PipelineError("İndirilen dosya bulunamadı.")
    _progress(job, 15, "download", "Video indirildi.", eta=False)
    return max(candidates, key=lambda p: p.stat().st_size)


def _extract_audio(video: Path, audio: Path, job: dict[str, Any]) -> None:
    _progress(job, 16, "audio", "Ses kanalı çıkarılıyor…", eta=False)
    _run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(video),
            "-vn",
            "-ac",
            "1",
            "-ar",
            "16000",
            "-c:a",
            "pcm_s16le",
            str(audio),
        ],
        timeout=900,
    )


def _get_model(job: dict[str, Any]):
    try:
        from faster_whisper import WhisperModel
    except ImportError as exc:  # pragma: no cover
        raise PipelineError(
            "faster-whisper kurulu değil. Sunucuda `pip install faster-whisper` çalıştırın."
        ) from exc

    key = f"{settings.whisper_model}|{settings.device}|{settings.compute_type}|{settings.cpu_threads}"
    if key in _MODEL_CACHE:
        return _MODEL_CACHE[key]

    manager.log(job, f"Whisper modeli yükleniyor: {settings.whisper_model} ({settings.device}/{settings.compute_type}).")
    _progress(job, 17, "transcribe", "Konuşma modeli yükleniyor…", eta=False)
    kwargs: dict[str, Any] = {
        "device": settings.device,
        "compute_type": settings.compute_type,
        "download_root": str(settings.models_dir),
    }
    if settings.cpu_threads > 0:
        kwargs["cpu_threads"] = settings.cpu_threads
    try:
        model = WhisperModel(settings.whisper_model, **kwargs)
    except Exception as exc:  # noqa: BLE001
        raise PipelineError(
            f"Whisper modeli yüklenemedi ({settings.whisper_model}). "
            f"Model adını veya internet bağlantısını kontrol edin. Ayrıntı: {exc}"
        ) from exc
    _MODEL_CACHE[key] = model
    return model


def _load_audio_samples(audio: Path, job: dict[str, Any]):
    """Read the 16 kHz mono WAV directly so PyAV's container parsing is not needed.

    faster-whisper accepts a float32 numpy array; feeding it the samples we
    already extracted keeps the pipeline compatible across PyAV versions.
    """
    try:
        import numpy as np
        import wave as wave_module

        with wave_module.open(str(audio), "rb") as wav:
            if wav.getsampwidth() != 2:
                return None
            rate = wav.getframerate()
            channels = wav.getnchannels()
            frames = wav.readframes(wav.getnframes())
        samples = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        if channels > 1:
            samples = samples.reshape(-1, channels).mean(axis=1)
        if rate != 16000:
            manager.log(job, f"Ses örnekleme hızı {rate} Hz; 16 kHz bekleniyordu.", "warning")
            return None
        return samples
    except Exception as exc:  # noqa: BLE001
        manager.log(job, f"Ses dosyası doğrudan okunamadı, PyAV kullanılacak: {exc}", "warning")
        return None


def _transcribe(
    audio: Path,
    total_duration: float,
    job: dict[str, Any],
    language: str,
) -> tuple[list[dict[str, Any]], str, float]:
    model = _get_model(job)
    _progress(job, 19, "transcribe", "Konuşma yazıya dökülüyor…")

    samples = _load_audio_samples(audio, job)
    source = samples if samples is not None else str(audio)

    last_save = 0.0
    segments: list[dict[str, Any]] = []
    try:
        iterator, info = model.transcribe(
            source,
            language=None if language in {"", "auto"} else language,
            vad_filter=True,
            word_timestamps=True,
            beam_size=5,
            condition_on_previous_text=False,
        )
        detected = getattr(info, "language", language or "tr") or "tr"
        probability = float(getattr(info, "language_probability", 0.0) or 0.0)
        for segment in iterator:
            _check_cancel(job)
            text = str(segment.text or "").strip()
            start = max(0.0, float(segment.start))
            end = min(total_duration, float(segment.end))
            words = []
            for word in getattr(segment, "words", None) or []:
                token = str(word.word or "").strip()
                if not token:
                    continue
                words.append(
                    {
                        "word": token,
                        "start": max(0.0, float(word.start)),
                        "end": min(total_duration, max(float(word.start) + 0.03, float(word.end))),
                    }
                )
            if text:
                segments.append({"start": start, "end": end, "text": text, "words": words})
            now = time.time()
            if now - last_save > 1.2 and total_duration > 0:
                last_save = now
                pct = 20 + min(27, (end / total_duration) * 27)
                _progress(job, pct, "transcribe", "Konuşma yazıya dökülüyor…")
    except PipelineError:
        raise
    except Exception as exc:  # noqa: BLE001
        raise PipelineError(f"Transkripsiyon başarısız oldu: {exc}") from exc

    if not segments:
        raise PipelineError(
            "Videoda konuşma bulunamadı. Müzik/efekt ağırlıklı videolarda otomatik klip çıkarılamıyor."
        )
    manager.log(
        job,
        f"{len(segments)} konuşma bölümü bulundu · dil: {detected} · güven: %{probability * 100:.0f}",
    )
    _progress(job, 48, "transcribe", "Transkript hazır. En iyi anlar seçiliyor…")
    return segments, detected, probability


def _layout_filter(aspect: str, layout: str, ass_name: str | None) -> tuple[str, int, int]:
    scale = max(0.5, min(1.0, settings.output_scale))
    if aspect == "16:9":
        width, height = 1920, 1080
        width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
        base = (
            f"[0:v]scale={width}:{height}:force_original_aspect_ratio=decrease,"
            f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=0x0B0B0B"
        )
    elif aspect == "1:1":
        width = height = 1080
        width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
        if layout == "crop":
            base = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
        else:
            base = (
                f"[0:v]split=2[bg][fg];"
                f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=20:2,eq=brightness=-0.22:saturation=0.85[bg2];"
                f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fg2];"
                f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2"
            )
    else:
        width, height = 1080, 1920
        width, height = int(width * scale) // 2 * 2, int(height * scale) // 2 * 2
        if layout == "crop":
            base = f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height}"
        else:
            base = (
                f"[0:v]split=2[bg][fg];"
                f"[bg]scale={width}:{height}:force_original_aspect_ratio=increase,"
                f"crop={width}:{height},boxblur=20:2,eq=brightness=-0.22:saturation=0.85[bg2];"
                f"[fg]scale={width}:{height}:force_original_aspect_ratio=decrease[fg2];"
                f"[bg2][fg2]overlay=(W-w)/2:(H-h)/2"
            )

    if ass_name:
        fonts = settings.fonts_dir_or_none()
        ass_option = f"ass={ass_name}"
        if fonts:
            escaped = str(fonts).replace("\\", "\\\\").replace(":", "\\:").replace("'", "\\'")
            ass_option += f":fontsdir='{escaped}'"
        base += f",{ass_option}"
    return base + "[v]", width, height


def _render_clip(
    *,
    source: Path,
    clip: dict[str, Any],
    index: int,
    total: float,
    job: dict[str, Any],
    clips_dir: Path,
    options: dict[str, Any],
    language: str,
    caption_language: str,
) -> dict[str, Any]:
    _check_cancel(job)
    start = max(0.0, float(clip["start"]))
    end = min(total, float(clip["end"]))

    words = [dict(word) for word in clip.get("words", []) if start - 0.3 <= float(word["start"]) <= end + 0.3]
    if words:
        first_start = min(float(word["start"]) for word in words)
        last_end = max(float(word["end"]) for word in words)
        start = max(0.0, min(start, first_start) - 0.1)
        end = min(total, max(end, last_end) + 0.22)
    duration = max(2.0, end - start)

    relative_words = [
        {
            "word": word["word"],
            "start": max(0.0, float(word["start"]) - start),
            "end": max(0.06, float(word["end"]) - start),
        }
        for word in words
    ]

    aspect = options["aspect"]
    style = options["subtitle_style"]
    brand = options["brand"]
    captions_on = style != "none"
    cues = subtitles.build_cues(relative_words, aspect=aspect, style=style) if captions_on else []
    if cues and caption_language and caption_language != language:
        try:
            cues = translate.translate_cues(cues, language, caption_language)
        except translate.TranslationError as exc:
            raise PipelineError(str(exc)) from exc

    base = f"clip-{index:02d}"
    ass_name = f"{base}.ass" if cues else None
    srt_name = f"{base}.srt" if captions_on else None
    ass_path = clips_dir / ass_name if ass_name else None
    srt_path = clips_dir / srt_name if srt_name else None

    if ass_name and ass_path:
        subtitles.write_ass(
            cues,
            ass_path,
            aspect=aspect,
            style=style,
            brand=brand,
            font_pop=settings.font_pop,
            font_body=settings.font_body,
            language=caption_language or language,
        )
    if srt_path:
        subtitles.write_srt(cues, srt_path)

    filter_complex, width, height = _layout_filter(aspect, options["layout"], ass_name)
    video_name = f"{base}.mp4"
    video_path = clips_dir / video_name
    cmd = [
        "ffmpeg",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-ss",
        f"{start:.3f}",
        "-i",
        str(source),
        "-t",
        f"{duration:.3f}",
        "-filter_complex",
        filter_complex,
        "-map",
        "[v]",
        "-map",
        "0:a:0?",
        "-af",
        "loudnorm=I=-16:TP=-1.5:LRA=11",
        "-c:v",
        "libx264",
        "-preset",
        settings.render_preset,
        "-crf",
        str(settings.render_crf),
        "-pix_fmt",
        "yuv420p",
        "-r",
        "30",
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ar",
        "48000",
        "-movflags",
        "+faststart",
        str(video_path),
    ]
    try:
        _run(cmd, cwd=clips_dir, timeout=2400)
    except subprocess.TimeoutExpired as exc:
        raise PipelineError("Klip render süresi aşıldı. Daha kısa bir video deneyin.") from exc

    thumb_name = f"{base}.jpg"
    thumb_path = clips_dir / thumb_name
    try:
        _run(
            [
                "ffmpeg",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-ss",
                f"{min(2.0, duration / 2):.2f}",
                "-i",
                str(video_path),
                "-frames:v",
                "1",
                "-vf",
                "scale=540:-2",
                "-q:v",
                "3",
                str(thumb_path),
            ],
            timeout=120,
        )
    except Exception:
        thumb_path = None  # type: ignore[assignment]

    score = clip["score"]
    title = clip.get("title") or highlights.make_title(clip["text"], language)
    reason = clip.get("reason") or highlights.make_reason(score)
    social_text = clip["text"]
    if caption_language and caption_language != language:
        try:
            title, social_text = translate.translate_texts(
                [title, clip["text"][:420]], language, caption_language
            )
        except translate.TranslationError as exc:
            raise PipelineError(str(exc)) from exc
    social = social_module.make_social(title, social_text, caption_language or language, score)

    _check_cancel(job)
    clip_id_prefix = f"/api/jobs/{job['id']}"
    return {
        "index": index,
        "filename": video_name,
        "video_url": f"{clip_id_prefix}/clips/{video_name}",
        "thumb_url": f"{clip_id_prefix}/thumbs/{thumb_name}" if thumb_path else None,
        "subtitle_url": f"{clip_id_prefix}/subtitles/{srt_name}" if srt_name else None,
        "start": round(start, 2),
        "end": round(end, 2),
        "duration": round(duration, 2),
        "width": width,
        "height": height,
        "aspect": aspect,
        "aligned": {
            "start": bool(clip.get("clean_start")),
            "end": bool(clip.get("clean_end")),
        },
        "title": title,
        "reason": reason,
        "score": score,
        "transcript": re.sub(r"\s+", " ", clip["text"]).strip(),
        "social": social,
    }


def _make_zip(job_dir: Path, result: dict[str, Any], zip_path: Path) -> None:
    zip_path.parent.mkdir(parents=True, exist_ok=True)
    clips_dir = job_dir / "clips"
    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
        for clip in result.get("clips", []):
            for name in (clip["filename"], f"clip-{clip['index']:02d}.srt"):
                path = clips_dir / name
                if path.exists():
                    archive.write(path, arcname=f"clips/{name}", compress_type=zipfile.ZIP_STORED)
        for name, arcname in (
            ("transcript.txt", "transcript.txt"),
            ("analysis.json", "analysis.json"),
            ("social.txt", "social.txt"),
        ):
            path = job_dir / name
            if path.exists():
                archive.write(path, arcname=arcname)


def _write_outputs(
    job: dict[str, Any],
    job_dir: Path,
    *,
    result: dict[str, Any],
    segments: list[dict[str, Any]],
    detected_language: str,
) -> None:
    transcript = "\n".join(
        f"[{segment['start']:7.2f} → {segment['end']:7.2f}] {segment['text']}"
        for segment in segments
        if segment.get("text")
    )
    (job_dir / "transcript.txt").write_text(transcript, encoding="utf-8")

    social_lines = []
    for clip in result["clips"]:
        social_lines.append(f"## {clip['index']:02d} · {clip['title']}")
        social_lines.append(f"X:\n{clip['social']['x']}")
        social_lines.append(f"LinkedIn:\n{clip['social']['linkedin']}")
        social_lines.append(f"Bülten:\n{clip['social']['newsletter']}\n")
    (job_dir / "social.txt").write_text("\n".join(social_lines), encoding="utf-8")

    analysis = {
        "job_id": job["id"],
        "source": job["input"],
        "options": job["options"],
        "language": detected_language,
        "duration": result["duration"],
        "clips": result["clips"],
        "cost": result["cost"],
        "metrics": job.get("metrics", {}),
    }
    (job_dir / "analysis.json").write_text(
        json.dumps(analysis, ensure_ascii=False, indent=2, default=str),
        encoding="utf-8",
    )


def _cleanup(job_dir: Path) -> None:
    if settings.keep_source:
        return
    for name in ("source", "work"):
        path = job_dir / name
        if path.exists():
            shutil.rmtree(path, ignore_errors=True)


def run_pipeline(job: dict[str, Any]) -> None:
    job_id = job["id"]
    job_dir = manager.job_dir(job_id)
    clips_dir = job_dir / "clips"
    clips_dir.mkdir(parents=True, exist_ok=True)

    started_wall = time.time()
    job.setdefault("metrics", {})["started_ts"] = started_wall
    manager.update(
        job,
        status="running",
        stage="download",
        message="Video hazırlanıyor…",
        error=None,
        progress=1,
    )

    try:
        options = job["options"]
        _check_cancel(job)

        if job["input"]["type"] == "url":
            source = _download(job["input"]["url"], job, job_dir / "source")
        else:
            source = Path(job["input"]["path"])
            if not source.exists():
                raise PipelineError("Yüklenen dosya bulunamadı.")

        _progress(job, 15, "probe", "Video bilgileri okunuyor…", eta=False)
        probe = _probe(source)
        duration = float(probe["duration"])
        if duration > settings.max_duration_seconds:
            raise PipelineError(
                f"Video çok uzun ({duration / 60:.0f} dk). En fazla "
                f"{settings.max_duration_seconds / 60:.0f} dakikalık kayıtlar işlenebilir."
            )
        manager.log(
            job,
            f"Video: {duration / 60:.1f} dk · {probe['width']}x{probe['height']} · "
            f"{probe['video_codec']}/{probe['audio_codec']}",
        )

        audio = job_dir / "work" / "audio.wav"
        audio.parent.mkdir(parents=True, exist_ok=True)
        _extract_audio(source, audio, job)

        segments, detected, probability = _transcribe(
            audio,
            duration,
            job,
            str(options.get("language", "auto")),
        )
        _check_cancel(job)

        requested = int(options.get("clip_count", settings.default_clips))
        requested = max(1, min(requested, settings.max_clips))
        theoretical_max = max(1, int(duration // max(8.0, float(options["min_duration"]) * 0.75)))
        target_count = max(1, min(requested, theoretical_max))

        _progress(job, 50, "highlights", "Adaylar puanlanıyor…")
        chosen, selection_meta = highlights.choose_highlights(
            segments,
            duration,
            count=target_count,
            min_duration=float(options["min_duration"]),
            max_duration=float(options["max_duration"]),
            audio_path=audio,
            api_key=settings.openai_api_key,
            model=settings.openai_model,
            language=detected,
            log_fn=lambda message, level="info": manager.log(job, message, level),
        )
        if not chosen:
            raise PipelineError(
                "Yeterli uzunlukta konuşma bölümü bulunamadı. Daha uzun bir video veya "
                "daha kısa klip süresi deneyin."
            )
        manager.log(
            job,
            f"{selection_meta.get('candidates', 0)} adaydan {len(chosen)} klip seçildi "
            f"({sum(1 for c in chosen if c.get('clean_start') and c.get('clean_end'))} tam cümle, "
            f"{selection_meta.get('mode', 'heuristic')}).",
        )
        requested_caption = str(options.get("subtitle_language", "source") or "source").strip().lower()
        caption_language = detected if requested_caption in {"", "source", "auto"} else requested_caption
        if options.get("subtitle_style") == "none":
            # Altyazı kapalıysa çeviri de gerekmez; model boşuna yüklenmesin.
            caption_language = detected
        if caption_language != detected:
            if not translate.is_supported(caption_language):
                raise PipelineError(
                    f"'{caption_language}' dili için altyazı çevirisi desteklenmiyor."
                )
            if not translate.is_supported(detected):
                raise PipelineError(
                    f"Konuşma dili ({detected}) çeviri modelinde tanınmadı. "
                    "Konuşma dilini elle seçip tekrar deneyin."
                )
            _progress(job, 52, "translate", "Altyazılar çevriliyor…", eta=False)
            manager.log(
                job,
                f"Altyazılar {translate.language_name(detected)} → "
                f"{translate.language_name(caption_language)} çevriliyor "
                "(NLLB-200; ilk çalıştırmada ~620 MB model indirilir).",
            )
            try:
                translate.ensure_ready(lambda message: manager.log(job, message))
            except translate.TranslationError as exc:
                raise PipelineError(str(exc)) from exc
        else:
            _progress(job, 52, "translate", "Altyazı dili kaynakla aynı; çeviri atlandı.", eta=False)

        _progress(job, 54, "render", f"{len(chosen)} klip hazırlanıyor…")

        base_path = f"/api/jobs/{job_id}"
        clips: list[dict[str, Any]] = []
        for index, clip in enumerate(chosen, start=1):
            _check_cancel(job)
            pct = 54 + (index - 1) / max(1, len(chosen)) * 42
            _progress(job, pct, "render", f"Klip {index}/{len(chosen)} oluşturuluyor…")
            rendered = _render_clip(
                source=source,
                clip=clip,
                index=index,
                total=duration,
                job=job,
                clips_dir=clips_dir,
                options=options,
                language=detected,
                caption_language=caption_language,
            )
            clips.append(rendered)
            manager.log(job, f"Klip {index:02d} hazır · {rendered['duration']:.1f} sn · viral {rendered['score']['overall']}")

        if not clips:
            raise PipelineError("Klip oluşturulamadı.")

        elapsed = time.time() - started_wall
        llm_tokens = int(selection_meta.get("llm_tokens", 0) or 0)
        llm_cost = (
            (selection_meta.get("llm_prompt_tokens", 0) / 1_000_000) * 0.15
            + (selection_meta.get("llm_completion_tokens", 0) / 1_000_000) * 0.60
        )
        server_cost = elapsed / 3600 * settings.server_cost_per_hour_usd
        cost = {
            "processing_seconds": round(elapsed, 1),
            "server_cost_usd": round(server_cost, 4),
            "llm_cost_usd": round(llm_cost, 4),
            "total_usd": round(server_cost + llm_cost, 4),
            "llm_tokens": llm_tokens,
            "rate_per_hour_usd": settings.server_cost_per_hour_usd,
            "note": "Yerel Whisper + FFmpeg işlem süresi; sunucu saat ücreti üzerinden hesaplanır.",
        }

        result: dict[str, Any] = {
            "duration": round(duration, 2),
            "language": detected,
            "subtitle_language": caption_language,
            "language_probability": round(probability, 3),
            "clips": clips,
            "clip_count": len(clips),
            "requested_clip_count": requested,
            "options": job["options"],
            "selection": selection_meta,
            "cost": cost,
            "transcript_url": f"{base_path}/transcript",
            "download_url": f"{base_path}/download",
            "source": {
                "type": job["input"]["type"],
                "platform": job["input"].get("platform"),
                "filename": job["input"].get("filename"),
            },
        }
        job["result"] = result
        _write_outputs(job, job_dir, result=result, segments=segments, detected_language=detected)

        _progress(job, 97, "package", "İndirme arşivi hazırlanıyor…")
        _make_zip(job_dir, result, job_dir / "exports" / "clipss.zip")
        _check_cancel(job)

        manager.update(
            job,
            status="completed",
            stage="done",
            message=f"{len(clips)} klip hazır.",
            progress=100,
            eta_seconds=0,
            result=result,
            metrics={
                **job.get("metrics", {}),
                "finished_ts": time.time(),
                "processing_seconds": round(elapsed, 1),
                "compute_cost_usd": cost["server_cost_usd"],
            },
        )
        manager.log(job, f"Tamamlandı · {len(clips)} klip · {elapsed / 60:.1f} dk işlem.")
        _cleanup(job_dir)

    except Cancelled:
        manager.update(
            job,
            status="cancelled",
            stage="cancelled",
            message="İş iptal edildi.",
            eta_seconds=None,
        )
        manager.log(job, "İş kullanıcı tarafından iptal edildi.", "warning")
        _cleanup(job_dir)
    except PipelineError as exc:
        manager.update(
            job,
            status="failed",
            stage="failed",
            message=str(exc),
            error=str(exc),
            eta_seconds=None,
        )
        manager.log(job, str(exc), "error")
        _cleanup(job_dir)
    except Exception as exc:  # noqa: BLE001
        log.exception("Pipeline error for job %s", job_id)
        message = f"Beklenmeyen bir hata oluştu: {exc}"
        manager.update(
            job,
            status="failed",
            stage="failed",
            message=message,
            error=message,
            eta_seconds=None,
        )
        manager.log(job, message, "error")
        _cleanup(job_dir)
