"""Connections to OpenAI-compatible endpoints, stored in user/connections.json.

A connection is a plain dict — the integration surface for the later chat phase:
    {"api_url", "api_key", "name", "reasoning_effort"}
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

REASONING_EFFORT = "high"  # default saved per connection; chat requests will send it


def connections_path(user_dir: Path) -> Path:
    return user_dir / "connections.json"


def ensure_user_dir(user_dir: Path) -> None:
    user_dir.mkdir(parents=True, exist_ok=True)


def load_connections(user_dir: Path) -> list[dict]:
    path = connections_path(user_dir)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_connection(user_dir: Path, api_url: str, api_key: str) -> list[dict]:
    """Add or update (dedupe by URL) a connection; returns the full new list."""
    conn = {
        "api_url": api_url.rstrip("/"),
        "api_key": api_key,
        "name": urlsplit(api_url).netloc or api_url,
        "reasoning_effort": REASONING_EFFORT,
    }
    conns = [c for c in load_connections(user_dir) if c["api_url"] != conn["api_url"]]
    conns.append(conn)
    connections_path(user_dir).write_text(json.dumps(conns, indent=2), encoding="utf-8")
    return conns


def fetch_models(conn: dict) -> list[str]:
    """GET {base}/models — the OpenAI-compatible model list. Blocking: run in a worker."""
    headers = {"Authorization": f"Bearer {conn['api_key']}"} if conn.get("api_key") else {}
    req = urllib.request.Request(conn["api_url"].rstrip("/") + "/models", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [m["id"] for m in data["data"]]
