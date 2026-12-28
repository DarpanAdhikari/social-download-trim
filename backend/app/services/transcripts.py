"""Discover and fetch timed captions exposed by yt-dlp supported sites."""
import html
import json
import re
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

import yt_dlp

from ..core.security import UrlError, normalize_url

CAPTION_EXTS = {"vtt", "srt", "ttml", "tt", "dfxp", "srv1", "srv2", "srv3", "json3", "json"}


def caption_tracks(info: dict) -> list[dict[str, Any]]:
    """Return safe language descriptors, never the extractor-provided caption URLs."""
    tracks: dict[str, dict[str, Any]] = {}
    for key, automatic in (("subtitles", False), ("automatic_captions", True)):
        for lang, formats in (info.get(key) or {}).items():
            if not any((f.get("ext") or "").lower() in CAPTION_EXTS for f in formats or []):
                continue
            # Prefer human captions when both tracks exist for the same language.
            if lang not in tracks or not automatic:
                tracks[lang] = {"code": lang, "label": lang, "automatic": automatic}
    return sorted(tracks.values(), key=lambda t: (not t["code"].lower().startswith("en"), t["automatic"], t["code"]))[:150]


def _seconds(value: str | None) -> float | None:
    if not value:
        return None
    value = value.strip().replace(",", ".")
    try:
        if value.endswith("ms"):
            return float(value[:-2]) / 1000
        if value.endswith("s"):
            return float(value[:-1])
        if value.endswith("m"):
            return float(value[:-1]) * 60
        if value.endswith("h"):
            return float(value[:-1]) * 3600
        parts = value.split(":")
        result = 0.0
        for part in parts:
            result = result * 60 + float(part)
        return result
    except (TypeError, ValueError):
        return None


def _clean_text(value: str) -> str:
    value = re.sub(r"<[^>]*>", " ", value)
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def _vtt_or_srt(text: str) -> list[dict[str, Any]]:
    result: list[dict[str, Any]] = []
    lines = text.lstrip("\ufeff").splitlines()
    i = 0
    timing = re.compile(r"^\s*(\d{1,}:)?\d{2}:\d{2}(?:[.,]\d+)?\s*-->\s*(\d{1,}:)?\d{2}:\d{2}(?:[.,]\d+)?")
    stamp = re.compile(r"\d{1,}:\d{2}:\d{2}(?:[.,]\d+)?|\d{2}:\d{2}(?:[.,]\d+)?")
    while i < len(lines):
        match = timing.match(lines[i])
        if not match:
            i += 1
            continue
        times = stamp.findall(lines[i])
        if len(times) < 2:
            i += 1
            continue
        start, end = _seconds(times[0]), _seconds(times[1])
        i += 1
        cue = []
        while i < len(lines) and lines[i].strip():
            cue.append(lines[i])
            i += 1
        value = _clean_text(" ".join(cue))
        if start is not None and value:
            result.append({"start": start, "end": end if end is not None and end > start else start + 2, "text": value})
    return result


def _json3(text: str) -> list[dict[str, Any]]:
    data = json.loads(text)
    result = []
    for event in data.get("events", []):
        pieces = [s.get("utf8", "") for s in event.get("segs", [])]
        value = _clean_text("".join(pieces))
        if not value or event.get("tStartMs") is None:
            continue
        start = float(event["tStartMs"]) / 1000
        end = start + float(event.get("dDurationMs") or 2000) / 1000
        result.append({"start": start, "end": end, "text": value})
    return result


def _xml_captions(text: str) -> list[dict[str, Any]]:
    root = ET.fromstring(text)
    result = []
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1].lower()
        if tag not in {"p", "text"}:
            continue
        attrs = {k.rsplit("}", 1)[-1].lower(): v for k, v in node.attrib.items()}
        start = _seconds(attrs.get("begin") or attrs.get("start"))
        end = _seconds(attrs.get("end"))
        if end is None and start is not None:
            end = start + (_seconds(attrs.get("dur")) or 2)
        value = _clean_text("".join(node.itertext()))
        if start is not None and value:
            result.append({"start": start, "end": max(end or start + 2, start), "text": value})
    return result


def parse_captions(text: str, ext: str) -> list[dict[str, Any]]:
    ext = ext.lower()
    if ext in {"json3", "json"}:
        return _json3(text)
    if ext in {"ttml", "tt", "dfxp", "srv1", "srv2", "srv3"} or text.lstrip().startswith("<"):
        try:
            return _xml_captions(text)
        except ET.ParseError:
            pass
    return _vtt_or_srt(text)


def fetch_transcript(raw_url: str, lang: str) -> dict[str, Any]:
    """Fetch one caption language into a temporary directory and return timed cues."""
    if not lang or len(lang) > 32 or not re.fullmatch(r"[A-Za-z0-9._-]+", lang):
        raise UrlError("Choose a valid transcript language.")
    url = normalize_url(raw_url)
    with TemporaryDirectory(prefix="ev-transcript-") as tmp:
        opts = {
            "quiet": True,
            "no_warnings": True,
            "noplaylist": True,
            "skip_download": True,
            "writesubtitles": True,
            "writeautomaticsub": True,
            "subtitleslangs": [lang],
            "subtitlesformat": "vtt/best",
            "outtmpl": str(Path(tmp) / "%(id)s.%(ext)s"),
            "socket_timeout": 20,
            "retries": 2,
        }
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as exc:
            raise UrlError("Could not fetch this transcript from the source site.") from exc
        requested = (info or {}).get("requested_subtitles") or {}
        selected = requested.get(lang)
        if not selected:
            raise UrlError("A transcript is no longer available in that language.")
        filepath = selected.get("filepath")
        path = Path(filepath) if filepath else None
        if path is None or not path.is_file():
            candidates = list(Path(tmp).glob("*"))
            path = next((p for p in candidates if p.is_file() and p.suffix.lstrip(".").lower() in CAPTION_EXTS), None)
        if path is None or not path.is_file():
            raise UrlError("The source did not provide a downloadable transcript.")
        try:
            raw = path.read_text(encoding="utf-8", errors="replace")
            segments = parse_captions(raw, path.suffix.lstrip("."))
        except (OSError, ValueError, ET.ParseError) as exc:
            raise UrlError("The source transcript format could not be read.") from exc
        if not segments:
            raise UrlError("This caption track has no readable timed transcript.")
        manual = (info or {}).get("subtitles") or {}
        return {"language": lang, "automatic": lang not in manual, "segments": segments[:30000]}
