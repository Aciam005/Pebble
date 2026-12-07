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
import re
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


def fetch_models(conn: dict) -> list[dict]:
    """GET {base}/models — the OpenAI-compatible model list, raw data[] entries:
    an "id" plus whatever caps the provider embeds (context length, pricing).
    Blocking: run in a worker."""
    headers = {"Authorization": f"Bearer {conn['api_key']}"} if conn.get("api_key") else {}
    req = urllib.request.Request(conn["api_url"].rstrip("/") + "/models", headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["data"]


CAP_KEYS = ("contextLength", "promptPrice", "completionPrice")


def model_caps(entry: dict) -> dict:
    """A /models entry's context limit and per-token prices — OpenRouter,
    LiteLLM and vLLM put them inside data[] (context_length / max_model_len,
    pricing.prompt / pricing.completion); a bare {id} entry yields {}."""
    caps: dict = {}
    context = entry.get("context_length") or entry.get("max_model_len")
    if isinstance(context, int) and context > 0:
        caps["contextLength"] = context
    pricing = entry.get("pricing")
    if isinstance(pricing, dict):
        for key, field in (("promptPrice", "prompt"), ("completionPrice", "completion")):
            try:
                caps[key] = float(pricing.get(field))
            except (TypeError, ValueError):
                continue  # missing or non-numeric — unknown stays unknown
    return caps


def show_url(conn: dict) -> str:
    """Ollama's native model-details endpoint, derived from the OpenAI-compat base
    (…/v1 → origin + /api) — works for ollama.com and localhost alike."""
    parts = urlsplit(conn["api_url"])
    return f"{parts.scheme}://{parts.netloc}/api/show"


def _show_context_length(show: dict) -> int | None:
    """Ollama's context window: the num_ctx the user set, else the model's
    trained maximum (model_info["<arch>.context_length"]).
    shortcut: an unset num_ctx leaves Ollama's runtime default (~4096)
    undiscoverable via API — the trained max stands in for it."""
    params = show.get("parameters")
    if isinstance(params, dict):
        try:
            return int(params["num_ctx"])
        except (KeyError, TypeError, ValueError):
            pass
    elif isinstance(params, str):  # newer Ollama sends the raw PARAMETER block
        found = re.search(r"num_ctx\s+(\d+)", params)
        if found:
            return int(found.group(1))
    info = show.get("model_info") or {}
    arch = info.get("general.architecture")
    context = info.get(f"{arch}.context_length") if arch else None
    return context if isinstance(context, int) else None


def fetch_reasoning_levels(conn: dict, model: str) -> dict:
    """POST {origin}/api/show — everything the payload offers: thinking levels
    ({"values", "default"}) and the context length, {} when the model exposes
    neither. One call, both caps. Blocking: run in a worker."""
    headers = {"Content-Type": "application/json"}
    if conn.get("api_key"):
        headers["Authorization"] = f"Bearer {conn['api_key']}"
    req = urllib.request.Request(
        show_url(conn), data=json.dumps({"model": model}).encode("utf-8"), headers=headers
    )
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    out: dict = {}
    thinking = data.get("thinking")
    values = (thinking or {}).get("values")
    if values and values != [False]:  # omitted, or explicitly unsupported
        out["values"] = values
        out["default"] = thinking.get("default")
    context = _show_context_length(data)
    if context:
        out["contextLength"] = context
    return out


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


def _pref_entry(prefs: dict, key: str) -> dict:
    """The prefs entry at key as a mutable dict — an old scalar value (a
    pre-caps thinking pick) migrates under "thinking" so nothing is lost."""
    entry = prefs.get(key)
    if isinstance(entry, dict):
        return dict(entry)
    return {"thinking": entry} if entry is not None else {}


def load_model_reasoning(user_dir: Path, api_url: str, model: str) -> object | None:
    value = load_model_prefs(user_dir).get(f"{api_url}|{model}")
    return value.get("thinking") if isinstance(value, dict) else value


def save_model_reasoning(user_dir: Path, api_url: str, model: str, level: object) -> None:
    """Remember a thinking-level pick per connection + model (model IDs collide
    across providers). The entry is a dict — caps keys survive the write."""
    prefs = load_model_prefs(user_dir)
    key = f"{api_url}|{model}"
    entry = _pref_entry(prefs, key)
    entry["thinking"] = level
    prefs[key] = entry
    model_prefs_path(user_dir).write_text(json.dumps(prefs, indent=2), encoding="utf-8")


def load_model_caps(user_dir: Path, api_url: str, model: str) -> dict:
    """A model's cached capabilities (context length, per-token prices),
    discovered at pick time — the footer reads them without a network trip.
    Old scalar entries (thinking-only) hold none."""
    value = load_model_prefs(user_dir).get(f"{api_url}|{model}")
    if isinstance(value, dict):
        return {k: value[k] for k in CAP_KEYS if k in value}
    return {}


def save_model_caps(user_dir: Path, api_url: str, model: str, caps: dict) -> None:
    """Merge a model's discovered capabilities into its prefs entry — the
    thinking pick and the caps share one entry per (connection, model)."""
    if not caps:
        return
    prefs = load_model_prefs(user_dir)
    key = f"{api_url}|{model}"
    entry = _pref_entry(prefs, key)
    entry.update(caps)
    prefs[key] = entry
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
