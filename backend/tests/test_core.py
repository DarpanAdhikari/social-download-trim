import base64, dataclasses, http.server, re, subprocess, threading, functools
from pathlib import Path
import pytest
from app.core import security
from app.core.security import UrlError, unwrap_url, host_allowed, normalize_url
from app.services import downloader, resolver
from app.services.downloader import DownloadRequest, parse_time, validate_trim, safe_name, build_opts


def test_unwrap_plain_and_missing_scheme():
    assert unwrap_url("  https://youtu.be/abc  ") == "https://youtu.be/abc"
    assert unwrap_url("www.tiktok.com/@a/video/1") == "https://www.tiktok.com/@a/video/1"

def test_unwrap_percent_and_base64():
    assert unwrap_url("https%3A%2F%2Fwww.youtube.com%2Fwatch%3Fv%3Dabc") == "https://www.youtube.com/watch?v=abc"
    b = base64.urlsafe_b64encode(b"https://www.instagram.com/reel/XYZ/").decode().rstrip("=")
    assert unwrap_url(b) == "https://www.instagram.com/reel/XYZ/"

@pytest.mark.parametrize("bad", ["", "   ", "ftp://x.com/a", "javascript:alert(1)"])
def test_unwrap_rejects(bad):
    with pytest.raises(UrlError):
        unwrap_url(bad)

def test_allowlist():
    assert host_allowed("www.youtube.com") and host_allowed("m.facebook.com") and host_allowed("vm.tiktok.com")
    assert not host_allowed("evil-youtube.com") and not host_allowed("youtube.com.evil.io")

def test_private_hosts_blocked():
    for h in ("127.0.0.1", "localhost", "10.0.0.5", "192.168.1.1", "169.254.169.254"):
        with pytest.raises(UrlError):
            security.assert_public_host(h)

def test_normalize_blocks_unsupported():
    with pytest.raises(UrlError):
        normalize_url("https://example.org/video.mp4", expand=False)

@pytest.mark.parametrize("v,exp", [("90", 90), ("1:30", 90), ("01:02:03", 3723), ("1:30.5", 90.5), ("", None), (None, None), (12, 12)])
def test_parse_time(v, exp):
    assert parse_time(v) == exp

@pytest.mark.parametrize("v", ["abc", "1:2:3:4", "-5", "1::2"])
def test_parse_time_bad(v):
    with pytest.raises(UrlError):
        parse_time(v)

def test_validate_trim():
    assert validate_trim(None, None, 100) == (None, None)
    assert validate_trim(10, 20, 100) == (10, 20)
    assert validate_trim(10, None, 100) == (10, None)
    assert validate_trim(0, 500, 100) == (None, None)      # covers everything -> no trim
    assert validate_trim(10, 500, 100) == (10, 100)        # end capped to the video length
    with pytest.raises(UrlError): validate_trim(20, 10, 100)
    with pytest.raises(UrlError): validate_trim(100, None, 100)

def test_safe_name():
    assert re.fullmatch(r"hello_worldvideo_\d{6}\.mp4", safe_name("Hello: World/Video?", "mp4"))
    assert re.fullmatch(r"song_\d{6}_clip_1m05s-2m05s\.mp3", safe_name("Song", "mp3", 65, 125))
    assert re.fullmatch(r"song_\d{6}_clip_0m10s-end\.mp3", safe_name("Song", "mp3", 10, None))

def test_build_opts_mp4_and_mp3_and_clip():
    r = DownloadRequest("u", "mp4", 720, 5, 15, 100)
    o = build_opts(r, "x.%(ext)s")
    assert "height<=720" in o["format"] and o["merge_output_format"] == "mp4"
    assert o["force_keyframes_at_cuts"] and "download_ranges" in o
    m = build_opts(DownloadRequest("u", "mp3", 320), "x.%(ext)s")
    assert m["postprocessors"][0]["preferredquality"] == "320" and "download_ranges" not in m
    with pytest.raises(UrlError): build_opts(DownloadRequest("u", "avi"), "x")

def test_resolver_shape():
    info = {"id": "a", "title": "T", "thumbnail": "http://t/x.jpg", "duration": 125, "uploader": "U", "extractor_key": "Youtube",
            "formats": [{"vcodec": "avc1", "height": 1080}, {"vcodec": "avc1", "height": 360}, {"vcodec": "none"}]}
    d = resolver._shape(info, "https://youtu.be/a")
    assert d["platform"] == "YouTube" and d["qualities"][0] == 1080 and 2160 not in d["qualities"] and d["duration"] == 125
    assert d["embed_url"].startswith("https://www.youtube.com/embed/a")

def test_resolver_uses_short_side_for_portrait():
    info = {"id": "a", "title": "T", "duration": 10, "extractor_key": "Tiktok",
            "formats": [{"vcodec": "avc1", "width": 1080, "height": 1920}]}
    d = resolver._shape(info, "https://www.tiktok.com/@a/video/1")
    assert d["qualities"][0] == 1080

def test_build_opts_best_quality_and_portrait_filter():
    assert build_opts(DownloadRequest("u", "mp4", 0), "x")["format"] == "bv*+ba/b"
    portrait = build_opts(DownloadRequest("u", "mp4", 720), "x")["format"]
    assert "width<=720" in portrait and "height<=720" in portrait

# ---- end-to-end against a local file (no internet): real yt-dlp + ffmpeg, mp4 clip and mp3 clip ----
@pytest.fixture()
def local_site(tmp_path, monkeypatch):
    src = tmp_path / "site"; src.mkdir()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=25", "-f", "lavfi", "-i", "sine=frequency=440",
                    "-t", "12", "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", str(src / "clip.mp4")], check=True)
    class RangeHandler(http.server.SimpleHTTPRequestHandler):
        """SimpleHTTPRequestHandler + single-range support (ffmpeg seeks with Range requests)."""
        def log_message(self, *a): pass
        def do_GET(self):
            rng = self.headers.get("Range"); path = Path(self.translate_path(self.path))
            if not rng or not path.is_file(): return super().do_GET()
            data = path.read_bytes(); a, _, b = rng.replace("bytes=", "").partition("-")
            a = int(a or 0); b = int(b) if b else len(data) - 1; b = min(b, len(data) - 1)
            self.send_response(206); self.send_header("Content-Type", "video/mp4"); self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {a}-{b}/{len(data)}"); self.send_header("Content-Length", str(b - a + 1)); self.end_headers()
            try: self.wfile.write(data[a:b + 1])
            except BrokenPipeError: pass
        def end_headers(self):
            self.send_header("Accept-Ranges", "bytes"); super().end_headers()
    h = functools.partial(RangeHandler, directory=str(src))
    class Q(http.server.ThreadingHTTPServer): pass
    srv = Q(("127.0.0.1", 0), h); threading.Thread(target=srv.serve_forever, daemon=True).start()
    s2 = dataclasses.replace(security.settings, allowed_domains=("127.0.0.1",))
    monkeypatch.setattr(security, "settings", s2)
    monkeypatch.setattr(security, "assert_public_host", lambda host: None)
    yield f"http://127.0.0.1:{srv.server_port}/clip.mp4"
    srv.shutdown()

def _dur(p):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(p)], capture_output=True, text=True).stdout
    return float(out)

def test_e2e_full_mp4(local_site, tmp_path):
    p, name = downloader.download(DownloadRequest(local_site, "mp4", 720, duration=12), tmp_path / "o")
    assert p.suffix == ".mp4" and 11 < _dur(p) < 13

def test_e2e_trim_mp4(local_site, tmp_path):
    seen = []
    p, name = downloader.download(DownloadRequest(local_site, "mp4", 720, 3, 8, 12), tmp_path / "o", progress=seen.append)
    assert 4 < _dur(p) < 6.5, _dur(p)
    assert "_clip_0m03s-0m08s" in name and seen[-1]["stage"] == "done"

def test_e2e_trim_mp3(local_site, tmp_path):
    p, name = downloader.download(DownloadRequest(local_site, "mp3", 192, 2, 6, 12), tmp_path / "o")
    assert p.suffix == ".mp3" and 3 < _dur(p) < 5.5, _dur(p)
