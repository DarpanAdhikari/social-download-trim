# Extract Video

Paste social-media links, preview videos and photo carousels, then download MP4 / MP3 or the carousel images, optionally only a trimmed clip. See `PLAN.md` for the full plan and phase status.

Highlights:
- Inline video preview inside the card (platform player or direct stream) with exact clip-range playback, plus a full-screen carousel viewer.
- Trim controls with a live playhead: set Start or End from the current video position, then preview the clip before downloading.
- Carousel selection, per-item saving, and ZIP download.
- Download progress with speed/ETA, cancel, and automatic file saving when a job finishes.
- Preview and download free site-provided transcripts, with timed-line highlighting and seeking where the player supports it.
- Remote media is streamed through a safe proxy with Range support, so CDN-locked thumbnails and videos still preview.

## Run locally
Needs Python 3.12 and ffmpeg (`sudo apt install ffmpeg`).

```bash
cd backend
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

python -m pytest -q

python -m app.cli info "https://youtu.be/XXXXXXXXXXX"
python -m app.cli get  "https://youtu.be/XXXXXXXXXXX" --kind mp4 --quality 720
python -m app.cli get  "https://youtu.be/XXXXXXXXXXX" --kind mp3 --quality 192 --start 0:10 --end 0:40
```
Files are written to `downloads/`.

## Run the web app

On Linux and macOS, the root `make` command prepares the Python and npm environments when needed, then starts the API and frontend together. By default the API uses port 5005, avoiding the common 8000 conflict; set `EV_PORT` to choose another backend port. It requires Python 3.12+, Node.js/npm, and ffmpeg. Press Ctrl+C to stop both servers.

```bash
make
```

Open `http://localhost:5173`. The API runs at `http://127.0.0.1:5005` by default.

To start the API by itself, run it from `backend/`:

```bash
python3.12 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

To manage the Vite frontend separately, run it in another terminal:

```bash
cd frontend
npm install
npm run dev
```

Open the URL printed by Vite. For a production build, run `npm run build` in `frontend/`; the API serves `frontend/dist` automatically when it exists. The API docs are at `/docs`. Jobs and metadata are stored in `backend/jobs.sqlite3`; downloads go to `downloads/` and expire after 30 minutes by default. Set `EV_DOWNLOAD_DIR`, `EV_DATABASE_PATH`, `EV_FILE_TTL_MIN`, `EV_MAX_DURATION_SEC`, `EV_MAX_CLIP_SEC`, and `EV_REQUESTS_PER_MINUTE` to configure the server.

For another device on your network, bind Uvicorn to `0.0.0.0` and use a trusted reverse proxy with HTTPS and suitable access controls.

Keep yt-dlp current: `pip install -U yt-dlp`.
Only download content you own or have permission to use.
