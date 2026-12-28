"""Try the core from a terminal (no web server needed). Run from the backend/ folder:

  python -m app.cli info  <url>
  python -m app.cli get   <url> --kind mp4 --quality 720
  python -m app.cli get   <url> --kind mp4 --quality 720 --audio-language en-us
  python -m app.cli get   <url> --kind mp3 --quality 192 --start 0:10 --end 0:40     # clip only
"""
import argparse
import json
import shutil
import sys

from .services.downloader import DownloadRequest, download, parse_time
from .services.resolver import resolve


def main() -> int:
    ap = argparse.ArgumentParser(prog="app.cli")
    sub = ap.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("info"); a.add_argument("url")
    g = sub.add_parser("get"); g.add_argument("url")
    g.add_argument("--kind", default="mp4", choices=["mp4", "mp3"])
    g.add_argument("--quality", type=int, default=None)
    g.add_argument("--start"); g.add_argument("--end")
    g.add_argument("--audio-language", help="preferred audio language (for example en-us)")
    args = ap.parse_args()
    if not shutil.which("ffmpeg"):
        print("WARNING: ffmpeg not found on PATH - merging / mp3 / trimming will fail.", file=sys.stderr)
    info = resolve(args.url)
    if args.cmd == "info":
        print(json.dumps(info, indent=2, ensure_ascii=False))
        return 0
    q = args.quality or (720 if args.kind == "mp4" else 192)
    req = DownloadRequest(args.url, args.kind, q, parse_time(args.start), parse_time(args.end), info.get("duration"), args.audio_language)
    path, name = download(req, progress=lambda p: print(f"\r{p['stage']:<12}{p.get('pct', 0):5.1f}%", end="", flush=True))
    print(f"\nSaved: {path}\nSuggested name: {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
