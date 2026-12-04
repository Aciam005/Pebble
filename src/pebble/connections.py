"""Connections to OpenAI-compatible endpoints, stored in ~/.pebble/connections.json.

A connection is a plain dict — the integration surface for the later chat phase:
    {"api_url", "api_key", "name", "reasoning_effort", "profile"}

PROFILES is the translation layer over the generic OpenAI-compatible API: each
profile is a preset (label + default URL) plus the provider extras it supports.
Ollama prefills its cloud URL and exposes per-model thinking levels via
/api/show; custom has no extras. New providers (Opencode GO, …) are new entries.
"""

from __future__ import annotations

import json
import urllib.request
from pathlib import Path
from urllib.parse import urlsplit

REASONING_EFFORT = "high"  # default saved per connection; chat requests will send it

SPINNER_TEXTS = (  # seeded into ~/.pebble/spinner_texts.json — edit the file to customize the bar
    "Cogitating...",
    "Hitting Keyboards...",
    "Slamming head against wall...",
    "Reticulating splines...",
    "Bribing the tokens...",
    "Reading the manual...",
)

PROFILES = {
    "custom": {"label": "Custom (OpenAI-Compatible)"},
    "ollama": {
        "label": "Ollama",
        "url": "https://ollama.com/v1",
        "show": True,  # per-model thinking levels via {origin}/api/show
    },
    # shortcut: no prices yet — Ollama exposes none via API, only its HTML pricing page
}


def connections_path(user_dir: Path) -> Path:
    return user_dir / "connections.json"


def ensure_user_dir(user_dir: Path) -> None:
    """The home (~/.pebble by default) on first launch, plus its skills/ folder —
    an empty, discoverable place to drop skills into."""
    user_dir.mkdir(parents=True, exist_ok=True)
    (user_dir / "skills").mkdir(exist_ok=True)


def load_connections(user_dir: Path) -> list[dict]:
    path = connections_path(user_dir)
    if not path.exists():
        return []
    return json.loads(path.read_text(encoding="utf-8"))


def save_connection(
    user_dir: Path, api_url: str, api_key: str, profile: str = "custom"
) -> list[dict]:
    """Add or update (dedupe by URL) a connection; returns the full new list."""
    conn = {
        "api_url": api_url.rstrip("/"),
        "api_key": api_key,
        "name": urlsplit(api_url).netloc or api_url,
        "reasoning_effort": REASONING_EFFORT,
        "profile": profile,
    }
    conns = [c for c in load_connections(user_dir) if c["api_url"] != conn["api_url"]]
    conns.append(conn)
    connections_path(user_dir).write_text(json.dumps(conns, indent=2), encoding="utf-8")
    return conns


def spinner_texts_path(user_dir: Path) -> Path:
    return user_dir / "spinner_texts.json"


def load_spinner_texts(user_dir: Path) -> list[str]:
    """The working bar's phrases: ~/.pebble/spinner_texts.json, seeded with the
    defaults on first launch. A missing, corrupt, or emptied file never
    blocks a boot — the defaults serve."""
    path = spinner_texts_path(user_dir)
    if not path.exists():
        path.write_text(json.dumps(SPINNER_TEXTS, indent=2), encoding="utf-8")
        return list(SPINNER_TEXTS)
    try:
        texts = json.loads(path.read_text(encoding="utf-8"))
    except ValueError:
        return list(SPINNER_TEXTS)  # shortcut: a corrupt file is left alone, defaults serve
    if isinstance(texts, list):
        strings = [t for t in texts if isinstance(t, str)]
        if strings:
            return strings
    return list(SPINNER_TEXTS)


def fetch_models(conn: dict) -> list[str]:
    """GET {base}/models — the OpenAI-compatible model list. Blocking: run in a worker."""
    headers = {"Authorization": f"Bearer {conn['api_key']}"} if conn.get("api_key") else {}
    req = urllib.request.Request(conn["api_url"].rstrip("/") + "/models", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return [m["id"] for m in data["data"]]


def show_url(conn: dict) -> str:
    """Ollama's native model-details endpoint, derived from the OpenAI-compat base
    (…/v1 → origin + /api) — works for ollama.com and localhost alike."""
    parts = urlsplit(conn["api_url"])
    return f"{parts.scheme}://{parts.netloc}/api/show"


def fetch_reasoning_levels(conn: dict, model: str) -> dict | None:
    """POST {origin}/api/show — the thinking levels a model supports, or None when it
    has no thinking metadata. Blocking: run in a worker."""
    headers = {"Content-Type": "application/json"}
    if conn.get("api_key"):
        headers["Authorization"] = f"Bearer {conn['api_key']}"
    req = urllib.request.Request(
        show_url(conn), data=json.dumps({"model": model}).encode("utf-8"), headers=headers
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    thinking = data.get("thinking")
    values = (thinking or {}).get("values")
    if not values or values == [False]:  # omitted, or explicitly unsupported
        return None
    return {"values": values, "default": thinking.get("default")}


def level_name(value: object) -> str:
    """A thinking level as the UI shows it — API booleans are on/off controls."""
    return {True: "on", False: "off"}.get(value, str(value))


def model_prefs_path(user_dir: Path) -> Path:
    return user_dir / "model_prefs.json"


def load_model_prefs(user_dir: Path) -> dict:
    path = model_prefs_path(user_dir)
    if not path.exists():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def load_model_reasoning(user_dir: Path, api_url: str, model: str) -> object | None:
    return load_model_prefs(user_dir).get(f"{api_url}|{model}")


def save_model_reasoning(user_dir: Path, api_url: str, model: str, level: object) -> None:
    """Remember a thinking-level pick per connection + model (model IDs collide
    across providers)."""
    prefs = load_model_prefs(user_dir)
    prefs[f"{api_url}|{model}"] = level
    model_prefs_path(user_dir).write_text(json.dumps(prefs, indent=2), encoding="utf-8")


def last_model_path(user_dir: Path) -> Path:
    return user_dir / "last_model.json"


def load_last_model(user_dir: Path) -> dict | None:
    """The last picked {connection, model} — the thinking half of the couple is
    the per-model pref in model_prefs.json, which the pick carries with it."""
    path = last_model_path(user_dir)
    if not path.exists():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def save_last_model(user_dir: Path, api_url: str, model: str) -> None:
    """Remember the pick across restarts: reapplied at startup and on /new."""
    last_model_path(user_dir).write_text(
        json.dumps({"connection": api_url, "model": model}), encoding="utf-8"
    )
