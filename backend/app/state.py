from __future__ import annotations

import copy
import json
import logging
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config import settings


log = logging.getLogger("clipss.jobs")


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


class JobManager:
    """Small, durable job registry.

    Jobs are kept in memory for fast polling and persisted as job.json so a
    restart does not lose completed results. A single-worker executor is the
    default because Whisper and x264 are CPU bound.
    """

    def __init__(self) -> None:
        self.jobs: dict[str, dict[str, Any]] = {}
        self.lock = threading.RLock()
        self.executor = ThreadPoolExecutor(
            max_workers=max(1, settings.max_workers),
            thread_name_prefix="clipss-job",
        )
        self._load_existing()

    # ------------------------------------------------------------------ utils
    def job_dir(self, job_id: str) -> Path:
        return settings.jobs_dir / job_id

    def _load_existing(self) -> None:
        for path in settings.jobs_dir.glob("*/job.json"):
            try:
                job = json.loads(path.read_text(encoding="utf-8"))
            except Exception as exc:  # pragma: no cover - corrupted file
                log.warning("Skipping unreadable job file %s: %s", path, exc)
                continue
            if job.get("status") in {"queued", "running"}:
                job["status"] = "failed"
                job["stage"] = "interrupted"
                job["message"] = "Sunucu yeniden başladı. Lütfen videoyu yeniden yükleyin."
                job["error"] = job["message"]
                job["updated_at"] = utc_now()
                try:
                    path.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
                except OSError:
                    pass
            self.jobs[job["id"]] = job
        log.info("%s job(s) loaded from disk", len(self.jobs))

    # ------------------------------------------------------------------ crud
    def create(self, *, input_data: dict[str, Any], options: dict[str, Any]) -> dict[str, Any]:
        job_id = uuid.uuid4().hex[:12]
        directory = self.job_dir(job_id)
        for name in ("source", "work", "clips"):
            (directory / name).mkdir(parents=True, exist_ok=True)

        now = utc_now()
        job: dict[str, Any] = {
            "id": job_id,
            "created_at": now,
            "updated_at": now,
            "status": "queued",
            "stage": "queued",
            "message": "Sıraya alındı",
            "progress": 0,
            "eta_seconds": None,
            "input": input_data,
            "options": options,
            "result": None,
            "error": None,
            "logs": [],
            "cancel_requested": False,
            "metrics": {},
        }
        with self.lock:
            self.jobs[job_id] = job
            self.save(job)
        self.log(job, "İş oluşturuldu.")
        return job

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self.lock:
            job = self.jobs.get(job_id)
            return job

    def save(self, job: dict[str, Any]) -> None:
        job["updated_at"] = utc_now()
        path = self.job_dir(job["id"]) / "job.json"
        tmp = path.with_suffix(".json.tmp")
        try:
            tmp.write_text(json.dumps(job, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(path)
        except OSError as exc:  # pragma: no cover - disk failure
            log.error("Could not persist job %s: %s", job.get("id"), exc)

    def update(self, job: dict[str, Any], **fields: Any) -> None:
        with self.lock:
            for key, value in fields.items():
                job[key] = value
            self.save(job)

    def log(self, job: dict[str, Any], message: str, level: str = "info") -> None:
        entry = {"at": utc_now(), "message": message, "level": level}
        with self.lock:
            logs = job.setdefault("logs", [])
            logs.append(entry)
            if len(logs) > 60:
                del logs[: len(logs) - 60]
            self.save(job)

    def request_cancel(self, job: dict[str, Any]) -> None:
        with self.lock:
            job["cancel_requested"] = True
            job["message"] = "İptal isteği alındı; sıradaki adımda durdurulacak."
            self.save(job)

    def cancelled(self, job: dict[str, Any]) -> bool:
        return bool(job.get("cancel_requested"))

    # ------------------------------------------------------------------ run
    def submit(self, job: dict[str, Any]) -> None:
        def runner() -> None:
            # Imported lazily so the API can start even if optional model
            # dependencies are still downloading.
            from .pipeline import run_pipeline

            try:
                run_pipeline(job)
            except Exception as exc:  # pragma: no cover - safety net
                log.exception("Unhandled pipeline failure for %s", job.get("id"))
                if job.get("status") not in {"failed", "cancelled", "completed"}:
                    self.update(
                        job,
                        status="failed",
                        stage="failed",
                        message="Beklenmeyen bir hata oluştu.",
                        error=str(exc),
                    )

        self.executor.submit(runner)

    def shutdown(self) -> None:
        self.executor.shutdown(wait=False, cancel_futures=True)

    # ------------------------------------------------------------------ views
    def public(self, job: dict[str, Any]) -> dict[str, Any]:
        data = copy.deepcopy(job)
        data.pop("cancel_requested", None)
        for key in ("source_path", "audio_path", "path"):
            data.get("input", {}).pop(key, None)
            data.get("metrics", {}).pop(key, None)
        data["has_result"] = bool(job.get("result"))
        return data


manager = JobManager()
