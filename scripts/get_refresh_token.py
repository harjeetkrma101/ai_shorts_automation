"""One-time local OAuth2 helper to obtain a YouTube refresh token."""

from __future__ import annotations

import argparse
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Run local OAuth flow using client_secrets.json and print YOUTUBE_REFRESH_TOKEN."
    )
    parser.add_argument(
        "--secrets",
        type=Path,
        default=Path("client_secrets.json"),
        help="Path to OAuth client_secrets.json downloaded from Google Cloud.",
    )
    args = parser.parse_args()

    if not args.secrets.exists():
        raise FileNotFoundError(
            f"Could not find {args.secrets}. Download your OAuth Desktop client JSON "
            "from Google Cloud Console and save it as client_secrets.json."
        )

    flow = InstalledAppFlow.from_client_secrets_file(str(args.secrets), scopes=SCOPES)
    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")

    if not creds.refresh_token:
        raise RuntimeError(
            "No refresh_token returned. Revoke app access in your Google Account "
            "permissions and re-run with prompt='consent'."
        )

    print("\n=== Add these to your .env or GitHub Secrets ===")
    print(f"YOUTUBE_REFRESH_TOKEN={creds.refresh_token}")


if __name__ == "__main__":
    main()
