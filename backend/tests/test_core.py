import base64, dataclasses, http.server, re, subprocess, threading, functools
from pathlib import Path
import pytest
from app.core import security
from app.core.security import UrlError, unwrap_url, host_allowed, normalize_url
from app.services import downloader, resolver
from app.services.downloader import DownloadRequest, parse_time, validate_trim, safe_name, build_opts
from app import main as api_main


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
    r = DownloadRequest("https://www.youtube.com/watch?v=abc", "mp4", 720, 5, 15, 100)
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

def test_resolver_marks_live_and_upcoming_without_losing_status():
    live = resolver._shape({"id": "a", "is_live": True, "live_status": "is_live", "extractor_key": "Youtube", "formats": []}, "https://youtu.be/a")
    upcoming = resolver._shape({"id": "b", "live_status": "is_upcoming", "extractor_key": "Youtube", "formats": []}, "https://youtu.be/b")
    assert live["is_live"] and not live["is_upcoming"] and live["live_status"] == "is_live"
    assert upcoming["is_upcoming"] and not upcoming["is_live"]

def test_active_live_job_is_allowed_and_upcoming_is_rejected(monkeypatch):
    submitted = {}
    def fake_submit(req, *args, **kwargs):
        submitted["request"] = req
        return {"id": "job"}
    monkeypatch.setattr(api_main, "resolve", lambda url: {
        "url": url, "title": "Live", "duration": 4 * 3600, "too_long": True,
        "is_live": True, "is_upcoming": False, "platform": "YouTube",
    })
    monkeypatch.setattr(api_main.jobs, "submit", fake_submit)
    monkeypatch.setattr(api_main.jobs, "public", lambda row: row)
    result = api_main.create_job(api_main.JobBody(url="https://youtu.be/live", kind="mp4", quality=720))
    assert result["id"] == "job" and submitted["request"].url == "https://youtu.be/live"

    monkeypatch.setattr(api_main, "resolve", lambda url: {"url": url, "is_live": False, "is_upcoming": True})
    with pytest.raises(api_main.HTTPException) as exc:
        api_main.create_job(api_main.JobBody(url="https://youtu.be/upcoming"))
    assert "has not started" in str(exc.value.detail)

def test_build_opts_best_quality_and_portrait_filter():
    assert build_opts(DownloadRequest("u", "mp4", 0), "x")["format"] == "bv*+ba/b"
    portrait = build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp4", 720), "x")["format"]
    assert "width<=720" in portrait and "height<=720" in portrait

def test_build_opts_selected_audio_language_is_a_constraint():
    opts = build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp4", 1080, audio_language="hi"), "x")
    assert "bv[height<=1080]" in opts["format"]
    assert "+ba[language^=hi]" in opts["format"]
    assert "/bv*+ba" not in opts["format"]
    assert "format_sort" not in opts

    audio = build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp3", 192, audio_language="hi"), "x")
    assert audio["format"] == "ba[language^=hi]"

    en_us = build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp4", 720, audio_language="en-us"), "x")
    assert "ba[language^=en-US]" in en_us["format"]
    english_mp3 = build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp3", 192, audio_language="en-us"), "x")
    assert english_mp3["format"] == "ba[language^=en-US]"

def test_unknown_audio_language_does_not_filter_formats():
    mp3 = build_opts(DownloadRequest("https://www.facebook.com/reel/123", "mp3", 192, audio_language="und"), "x")
    assert mp3["format"] == "bestaudio/best"
    mp4 = build_opts(DownloadRequest("https://www.facebook.com/reel/123", "mp4", 720, audio_language="und"), "x")
    assert "width<=720" in mp4["format"] and "height<=720" in mp4["format"]
    assert mp4["format"].endswith("/bv*+ba/b")

def test_h264_transcode_failure_keeps_source_mp4(tmp_path, monkeypatch):
    source = tmp_path / "source.mp4"
    source.write_bytes(b"valid merged source")
    pp = downloader.ForceH264PP()
    def fail(*args, **kwargs):
        raise downloader.PostProcessingError("encoder failed")
    monkeypatch.setattr(pp, "run_ffmpeg", fail)
    files, info = pp.run({"filepath": str(source), "ext": "mp4"})
    assert files == [] and info["filepath"] == str(source) and info["ext"] == "mp4"
    assert source.read_bytes() == b"valid merged source"
    assert not Path(str(source) + ".h264.mp4").exists()

def test_build_opts_rejects_invalid_audio_language():
    with pytest.raises(UrlError):
        build_opts(DownloadRequest("https://www.youtube.com/watch?v=abc", "mp4", 1080, audio_language="hi]/ba"), "x")

def test_friendly_format_not_available_is_site_neutral():
    msg = downloader._friendly("[facebook] abc: Requested format is not available. Use --list-formats for a list of available formats")
    assert "Facebook" not in msg and "YouTube" not in msg and "still processing" not in msg

def test_is_post_live(monkeypatch):
    class FakeYDL:
        payload = {"live_status": "post_live"}
        def __init__(self, opts): pass
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def extract_info(self, url, download=False, process=False):
            assert download is False and process is False
            return self.payload
    monkeypatch.setattr(downloader.yt_dlp, "YoutubeDL", FakeYDL)
    assert downloader._is_post_live("https://youtu.be/abc")
    FakeYDL.payload = {"live_status": "was_live"}
    assert not downloader._is_post_live("https://youtu.be/abc")
    FakeYDL.payload = {"_type": "playlist", "entries": [None, {"live_status": "post_live"}]}
    assert downloader._is_post_live("https://youtu.be/abc")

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
