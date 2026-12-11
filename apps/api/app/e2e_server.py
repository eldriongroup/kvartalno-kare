"""Deterministic loopback-only Feature 004 browser-test server."""

from pathlib import Path

import uvicorn

from app.main import create_app
from app.realtime.runtime import MultiplayerSettings

TICKET_FILE = Path(__file__).parents[2] / "web-e2e" / ".local-tickets.json"

app = create_app(
    MultiplayerSettings(
        enabled=True,
        allowed_origins=("http://localhost:4200",),
        ticket_file=str(TICKET_FILE),
    ),
    deterministic_tests=True,
)

if __name__ == "__main__":
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="warning")
