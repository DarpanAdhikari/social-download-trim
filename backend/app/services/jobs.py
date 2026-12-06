"""Persistent download jobs, bounded worker pool, and temporary-file cleanup."""
import logging
import sqlite3
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from ..core.config import settings
from ..core.security import UrlError
from .downloader import Cancelled, DownloadRequest, download

log = logging.getLogger("ev.jobs")
_lock = threading.RLock()
_pool = ThreadPoolExecutor(max_workers=2, thread_name_prefix="extract-video")
_started = False
_cancelled: set[str] = set()
ACTIVE = ("queued", "downloading", "processing")
PUBLIC = ("id", "status", "stage", "pct", "speed", "eta", "error", "filename", "size", "kind", "title", "created", "updated", "source_url", "thumbnail", "platform", "duration", "preview")


def _connect():
    settings.database_path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(settings.database_path, timeout=10)
    db.row_factory = sqlite3.Row
    return db


def initialize():
    with _connect() as db:
        db.execute("""CREATE TABLE IF NOT EXISTS jobs (
            id TEXT PRIMARY KEY, status TEXT NOT NULL, stage TEXT NOT NULL,
            pct REAL NOT NULL DEFAULT 0, speed REAL, eta INTEGER, error TEXT,
            filepath TEXT, filename TEXT, created REAL NOT NULL, updated REAL NOT NULL
        )""")
        have = {r["name"] for r in db.execute("PRAGMA table_info(jobs)")}
        for col, typ in (("title", "TEXT"), ("kind", "TEXT"), ("size", "INTEGER"), ("source_url", "TEXT"), ("thumbnail", "TEXT"), ("platform", "TEXT"), ("duration", "REAL"), ("preview", "INTEGER")):   # upgrade older databases
            if col not in have:
                db.execute(f"ALTER TABLE jobs ADD COLUMN {col} {typ}")
        db.execute("""CREATE TABLE IF NOT EXISTS history (
            url TEXT PRIMARY KEY, title TEXT, thumbnail TEXT, platform TEXT, payload TEXT NOT NULL, used REAL NOT NULL
        )""")
        db.execute("UPDATE jobs SET status='error', stage='error', error='Server restarted; please retry.', updated=? WHERE status IN ('queued','downloading','processing')", (time.time(),))
        db.commit()


def sweep(extra=None):
    """Delete expired jobs + their files, then orphan files nobody refers to (old .part files, crashed runs)."""
    ttl = settings.file_ttl_min * 60
    now = time.time()
    with _lock, _connect() as db:
        db.execute("DELETE FROM history WHERE used < ?", (now - settings.history_days * 86400,))
        for row in db.execute("SELECT id,filepath FROM jobs WHERE updated < ?", (now - ttl,)).fetchall():
            if row["filepath"]:
                Path(row["filepath"]).unlink(missing_ok=True)
            db.execute("DELETE FROM jobs WHERE id=?", (row["id"],))
        db.commit()
        known = {r[0] for r in db.execute("SELECT filepath FROM jobs WHERE filepath IS NOT NULL")}
    d = Path(settings.download_dir)
    if d.is_dir():
        for p in d.iterdir():
            if p.is_file() and str(p) not in known and now - p.stat().st_mtime > ttl + 600:
                p.unlink(missing_ok=True)
    if extra:
        extra(ttl)


def start_cleanup(extra=None):
    global _started
    if _started:
        return
    _started = True
    initialize()

    def loop():
        while True:
            try:
                sweep(extra)
            except Exception:
                log.exception("cleanup failed")
            time.sleep(60)
    threading.Thread(target=loop, name="job-cleanup", daemon=True).start()


def _update(job_id, **values):
    values["updated"] = time.time()
    with _lock, _connect() as db:
        db.execute("UPDATE jobs SET " + ",".join(f"{k}=?" for k in values) + " WHERE id=?", (*values.values(), job_id))
        db.commit()


def submit(req: DownloadRequest, title: str = "", meta: dict | None = None, preview: bool = False) -> dict:
    meta = meta or {}
    start_cleanup()
    job_id = uuid.uuid4().hex
    now = time.time()
    with _lock, _connect() as db:
        db.execute("INSERT INTO jobs(id,status,stage,title,kind,source_url,thumbnail,platform,duration,preview,created,updated) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                   (job_id, "queued", "queued", title, req.kind, meta.get("url"), meta.get("thumbnail"), meta.get("platform"), meta.get("duration"), 1 if preview else 0, now, now))
        db.commit()
    _pool.submit(_run, job_id, req)
    return get(job_id)


def _run(job_id, req):
    job = get(job_id)
    if not job or job_id in _cancelled or job["status"] == "cancelled":
        _cancelled.discard(job_id)
        return
    _update(job_id, status="downloading", stage="downloading")
    last = {"t": 0.0, "stage": ""}

    def progress(p):
        if job_id in _cancelled:
            raise Cancelled()
        stage = p.get("stage", "downloading")
        if stage == "done":                      # the file is not registered yet; run() marks the job done below
            return
        now = time.time()
        if stage == last["stage"] and now - last["t"] < 0.3:
            return
        last.update(t=now, stage=stage)
        _update(job_id, status="processing" if stage == "processing" else "downloading", stage=stage, pct=p.get("pct", 0), speed=p.get("speed"), eta=p.get("eta"))

    try:
        path, name = download(req, progress=progress)
        _update(job_id, status="done", stage="done", pct=100, filepath=str(path), filename=name, size=path.stat().st_size, speed=None, eta=None)
        log.info("job %s done: %s (%.1f MB)", job_id[:8], name, path.stat().st_size / 1e6)
    except Cancelled:
        _update(job_id, status="cancelled", stage="cancelled")
    except UrlError as exc:
        log.warning("job %s failed: %s", job_id[:8], exc)
        _update(job_id, status="error", stage="error", error=str(exc)[:300] or "Download failed.")
    except Exception as exc:
        log.exception("job %s crashed", job_id[:8])
        _update(job_id, status="error", stage="error", error="Something went wrong while downloading. Check the server log for details.")
    finally:
        _cancelled.discard(job_id)


def get(job_id: str):
    with _connect() as db:
        row = db.execute("SELECT * FROM jobs WHERE id=?", (job_id,)).fetchone()
    return dict(row) if row else None


def public(row: dict) -> dict:
    d = {k: row.get(k) for k in PUBLIC}
    d["expires"] = (row.get("updated") or 0) + settings.file_ttl_min * 60 if row["status"] == "done" else None
    d["download_url"] = f"/api/jobs/{row['id']}/file" if row["status"] == "done" else None
    return d


def cancel(job_id: str) -> bool:
    row = get(job_id)
    if not row or row["status"] not in ACTIVE:
        return False
    _cancelled.add(job_id)
    if row["status"] == "queued":
        _update(job_id, status="cancelled", stage="cancelled")
    return True


def remove(job_id: str) -> bool:
    cancel(job_id)
    with _lock, _connect() as db:
        row = db.execute("SELECT filepath FROM jobs WHERE id=?", (job_id,)).fetchone()
        if not row:
            return False
        if row["filepath"]:
            Path(row["filepath"]).unlink(missing_ok=True)
        db.execute("DELETE FROM jobs WHERE id=?", (job_id,))
        db.commit()
    return True


# ---------------------------------------------------------------- library: finished files and fetched links
def list_files(offset: int = 0, limit: int = 10) -> dict:
    """Finished downloads whose file still exists, newest first (preview copies are hidden)."""
    with _connect() as db:
        rows = [dict(r) for r in db.execute("SELECT * FROM jobs WHERE status='done' AND filepath IS NOT NULL AND COALESCE(preview,0)=0 ORDER BY updated DESC")]
    rows = [r for r in rows if Path(r["filepath"]).is_file()]
    return {"total": len(rows), "items": [public(r) for r in rows[offset:offset + limit]]}


def history_add(item: dict):
    import json
    with _lock, _connect() as db:
        db.execute("INSERT OR REPLACE INTO history(url,title,thumbnail,platform,payload,used) VALUES(?,?,?,?,?,?)",
                   (item["url"], item.get("title"), item.get("thumbnail"), item.get("platform"), json.dumps(item), time.time()))
        db.commit()


def history_list(offset: int = 0, limit: int = 10) -> dict:
    import json
    with _connect() as db:
        total = db.execute("SELECT COUNT(*) FROM history").fetchone()[0]
        rows = db.execute("SELECT payload,used FROM history ORDER BY used DESC LIMIT ? OFFSET ?", (limit, offset)).fetchall()
    return {"total": total, "items": [{**json.loads(r["payload"]), "used": r["used"]} for r in rows]}


def history_remove(url: str):
    with _lock, _connect() as db:
        db.execute("DELETE FROM history WHERE url=?", (url,))
        db.commit()
