import os, sys, tempfile
_tmp = tempfile.mkdtemp(prefix="ev-test-")
os.environ.setdefault("EV_DOWNLOAD_DIR", os.path.join(_tmp, "downloads"))
os.environ.setdefault("EV_DATABASE_PATH", os.path.join(_tmp, "jobs.sqlite3"))
sys.path.insert(0, os.path.dirname(__file__))
