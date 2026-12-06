"""Central settings. Override with environment variables (EV_*)."""
import os
from dataclasses import dataclass, field
from pathlib import Path


def _int(name: str, default: int) -> int:
    return int(os.environ.get(name, default))


@dataclass(frozen=True)
class Settings:
    download_dir: Path = Path(os.environ.get("EV_DOWNLOAD_DIR", Path(__file__).resolve().parents[3] / "downloads"))
    max_duration_sec: int = _int("EV_MAX_DURATION_SEC", 3 * 3600)   # refuse longer sources
    max_clip_sec: int = _int("EV_MAX_CLIP_SEC", 3 * 3600)           # longest trimmed clip
    max_filesize_mb: int = _int("EV_MAX_FILESIZE_MB", 1024)
    file_ttl_min: int = _int("EV_FILE_TTL_MIN", 6 * 24 * 60)        # delete finished files after this (default 6 days)
    history_days: int = _int("EV_HISTORY_DAYS", 30)                 # how long fetched links stay in the "Recent links" list
    resolve_cache_sec: int = _int("EV_RESOLVE_CACHE_SEC", 900)
    database_path: Path = Path(os.environ.get("EV_DATABASE_PATH", Path(__file__).resolve().parents[2] / "jobs.sqlite3"))
    requests_per_minute: int = _int("EV_REQUESTS_PER_MINUTE", 120)
    max_links_per_resolve: int = _int("EV_MAX_LINKS", 20)
    # host suffixes we accept (a host matches if it equals or ends with ".<suffix>")
    allowed_domains: tuple = (
        "youtube.com", "youtu.be", "facebook.com", "fb.watch", "fb.com", "instagram.com",
        "tiktok.com", "twitter.com", "x.com", "vimeo.com", "dailymotion.com", "reddit.com",
        "twitch.tv", "pinterest.com", "linkedin.com",
    )
    # hosts that are only redirectors; we follow them (safely) to find the real URL
    short_hosts: tuple = ("youtu.be", "fb.watch", "vm.tiktok.com", "vt.tiktok.com", "t.co", "pin.it", "on.fb.me")


settings = Settings()
