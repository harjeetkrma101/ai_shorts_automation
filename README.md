# Automated Daily AI YouTube Shorts Pipeline

Discovers a 3-month breakout AI topic from YouTube trends/search signals, avoids previously covered topics in `history.json`, generates a concise explainer script with Gemini, synthesizes voiceover (`edge-tts`) + word-level `.ass` captions (`faster-whisper`), renders a `1080x1920` vertical video with `ffmpeg`, and uploads it to YouTube via OAuth2.

## Prerequisites

- Python 3.11+
- `ffmpeg` and `ffprobe` on `PATH`
- API keys:
  - **Gemini API key** (`GEMINI_API_KEY`) from Google AI Studio
  - **Coverr API key** (`COVERR_API_KEY`) or **Pexels API key** (`PEXELS_API_KEY`) *(optional — falls back to procedural FFmpeg backgrounds if omitted)*
  - **YouTube Data API v3** enabled in Google Cloud Console:
    - Create an API key (`YOUTUBE_API_KEY`) for trend discovery
    - Create an **OAuth 2.0 Client ID (Desktop app)** and download `client_secrets.json`

## Local Setup

1. Create and activate a virtual environment, then install dependencies:
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # macOS/Linux:
   # source .venv/bin/activate
   pip install -r requirements.txt
   ```

2. Generate your YouTube OAuth2 refresh token (one-time):
   - Place `client_secrets.json` in the project root.
   - Run:
     ```bash
     python scripts/get_refresh_token.py
     ```
   - Authorize in the browser and copy the printed `YOUTUBE_REFRESH_TOKEN`.

3. Configure environment variables:
   ```bash
   cp .env.example .env
   ```
   Fill in `GEMINI_API_KEY`, `YOUTUBE_API_KEY`, `PEXELS_API_KEY`, `YOUTUBE_CLIENT_ID`, `YOUTUBE_CLIENT_SECRET`, and `YOUTUBE_REFRESH_TOKEN`.

4. Test locally without uploading or modifying `history.json`:
   ```bash
   python main.py --dry-run
   ```
   This outputs `output.mp4` in the project root.

5. Run the smoke test (verifies `edge-tts`, `faster-whisper`, and `ffmpeg` `1080x1920` + `.ass` rendering without API keys):
   ```bash
   pytest -v
   ```

## GitHub Actions Deployment

Add the following repository **Secrets** under **Settings -> Secrets and variables -> Actions**:
- `GEMINI_API_KEY`
- `YOUTUBE_API_KEY`
- `PEXELS_API_KEY`
- `YOUTUBE_CLIENT_ID`
- `YOUTUBE_CLIENT_SECRET`
- `YOUTUBE_REFRESH_TOKEN`
- `YOUTUBE_PRIVACY_STATUS` (optional, defaults to `private`)

The workflow `.github/workflows/daily_video.yml` runs daily at `13:00 UTC` (and can be triggered manually via **workflow_dispatch**) and commits `history.json` back to the repository after each upload.
