#!/usr/bin/env python3
"""AI Game Atlas MCP — free, stateless Streamable-HTTP MCP server.

Standard library only (Python 3.12): http.server, json, threading, urllib.parse.
No LLM. No external network calls. No auth. CORS *. $0 hosting (Render Free).

Endpoints
  POST /mcp (or /)        MCP JSON-RPC 2.0: initialize, ping, tools/list, tools/call,
                          notifications/* (202), batch arrays. Stateless — no session id.
  GET  /mcp               Service info JSON.
  DELETE /mcp             204 (stateless).
  OPTIONS /mcp            CORS preflight (204).
  GET  /health            Unauthenticated health check.
  GET  /llms.txt                          Plain-text tool guide for AI agents.
  GET  /.well-known/mcp/server-card.json  Machine-readable MCP server card.
  GET  /openapi.json                      OpenAPI 3.1 schema (ChatGPT Custom GPT Actions).
  GET  /api/{tool}  POST /api/{tool}      REST mirror of the 4 tools (for GPT Actions).
  GET  /                                  Service info HTML (or JSON with ?format=json).

Tools (deterministic):
  search_ai_indie_games, search_game_prompts, list_prompt_categories, get_build_resources

Run: python3 server.py            (PORT env, default 8080)
     python3 server.py --write-static   (writes llms.txt + server-card.json snapshots)
"""
from __future__ import annotations

import json
import os
import sys
import threading
import time
import traceback
from collections import deque
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import atlas  # noqa: E402  (same folder)

# --------------------------------------------------------------------------- #
# Constants
# --------------------------------------------------------------------------- #

SERVICE_NAME = "ai-game-atlas"
SERVICE_VERSION = "1.0.0"
SERVER_VERSION = "1.0.0"
UPGRADE_MODE = "off"  # fixed — no paid plans, no checkout links
AGENT_V = "1.1"
PROTOCOL_DEFAULT = "2025-03-26"
PROTOCOL_VERSIONS = ("2024-11-05", "2025-03-26", "2025-06-18", "2025-11-25")
RATE_LIMIT_JSONRPC_CODE = -32029
QUOTA_JSONRPC_CODE = -32030
TOOL_HUB_URL = "https://imloveleejoy-code.github.io/joyleestudio-tools/"
REPO_URL = "https://github.com/imloveleejoy-code/ai-game-atlas-mcp"
# Display brand (final brand name decided by Joy, 2026-12-24). The technical service name,
# repo name and onrender host stay ai-game-atlas-mcp per the deployment brief.
BRAND = "PlayForge"
BRAND_FULL = "PlayForge — AI Game Atlas MCP"
SITE_URL = "https://imloveleejoy-code.github.io/playforge/"

TOOL_NAMES = list(atlas.TOOL_NAMES)

_INSTRUCTIONS = (
    "PlayForge — AI Game Atlas MCP — free, read-only, deterministic data for AI-made indie games and "
    "game-development prompts. Tools: search_ai_indie_games (258 verified AI indie games across "
    "Steam, itch.io, Mobile, Roblox, Browser and YouTube, with the store's own AI disclosure excerpt "
    "and verified link), search_game_prompts (105 original game prompts: 10 free samples return the "
    "full prompt + negative rules; paid prompts show a 2-line preview and 'Coming soon' price only), "
    "list_prompt_categories (10 top x 6 sub = 60 categories), get_build_resources (64 Build Your Own "
    "platforms, toolkits, asset stores and YouTube creators). Use query='*' to browse with filters "
    "only. No auth. Free 20 tool calls per client key per UTC day. Checkout is not live — there are "
    "no purchase links."
)

# --------------------------------------------------------------------------- #
# Config / quota / limiter
# --------------------------------------------------------------------------- #


def _env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    try:
        return int(str(raw).strip()) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default


def _env_int_zero_ok(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        return max(0, int(str(raw).strip()))
    except (TypeError, ValueError):
        return default


def _env_bool_default(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or str(raw).strip() == "":
        return default
    return str(raw).strip().lower() not in ("0", "false", "no", "off")


def _env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    try:
        return float(str(raw).strip()) if raw not in (None, "") else default
    except (TypeError, ValueError):
        return default


class Config:
    def __init__(self):
        self.host = os.environ.get("HOST", "0.0.0.0").strip() or "0.0.0.0"
        self.port = _env_int("PORT", 8080)
        self.max_request_bytes = _env_int("MAX_REQUEST_BYTES", 1024 * 1024)
        self.free_calls_per_day = _env_int_zero_ok("FREE_CALLS_PER_DAY", 20)
        self.rate_limit_enabled = _env_bool_default("RATE_LIMIT_ENABLED", True)
        self.rate_limit_max_calls = _env_int("RATE_LIMIT_MAX_CALLS", 60)
        self.rate_limit_window_seconds = _env_float("RATE_LIMIT_WINDOW_SECONDS", 60.0)
        self.public_base_url = (
            os.environ.get("PUBLIC_BASE_URL")
            or os.environ.get("RENDER_EXTERNAL_URL")
            or ""
        ).rstrip("/")


class FreeDailyQuota:
    """Thread-safe in-memory 'N free calls per client key per UTC day' quota."""

    def __init__(self, free_calls_per_day: int = 20):
        self.limit = max(0, int(free_calls_per_day))
        self._lock = threading.Lock()
        self._usage: dict[str, tuple[str, int]] = {}

    @staticmethod
    def _utc_now(now: datetime | None) -> datetime:
        if now is None:
            return datetime.now(timezone.utc)
        if now.tzinfo is None:
            return now.replace(tzinfo=timezone.utc)
        return now.astimezone(timezone.utc)

    @staticmethod
    def _day(now: datetime) -> str:
        return now.strftime("%Y-%m-%d")

    @staticmethod
    def _reset_at(now: datetime) -> datetime:
        return (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)

    def peek(self, key: str, now: datetime | None = None) -> dict:
        n = self._utc_now(now)
        day = self._day(n)
        with self._lock:
            d, count = self._usage.get(key, (day, 0))
            used = count if d == day else 0
        reset = self._reset_at(n)
        retry = int((reset - n).total_seconds()) + 1
        unlimited = self.limit <= 0
        return {
            "allowed": unlimited or used < self.limit,
            "limit": self.limit,
            "used": used,
            "remaining": None if unlimited else max(0, self.limit - used),
            "unlimited": unlimited,
            "resets_at": reset.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "retry_after_seconds": retry,
        }

    def check_and_consume(self, key: str, now: datetime | None = None) -> dict:
        n = self._utc_now(now)
        day = self._day(n)
        with self._lock:
            if len(self._usage) > 10000:
                self._usage = {k: v for k, v in self._usage.items() if v[0] == day}
            d, count = self._usage.get(key, (day, 0))
            if d != day:
                count = 0
            unlimited = self.limit <= 0
            allowed = unlimited or count < self.limit
            if allowed:
                count += 1
                self._usage[key] = (day, count)
            reset = self._reset_at(n)
            retry = int((reset - n).total_seconds()) + 1
        return {
            "allowed": allowed,
            "limit": self.limit,
            "used": count,
            "remaining": None if unlimited else max(0, self.limit - count),
            "unlimited": unlimited,
            "resets_at": reset.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "retry_after_seconds": retry,
        }


class SlidingWindowRateLimiter:
    """Thread-safe per-client-IP sliding-window limiter for tools/call + /api/*."""

    def __init__(self, max_calls: int = 60, window_seconds: float = 60.0, enabled: bool = True):
        self.max_calls = max(0, int(max_calls or 0))
        self.window_seconds = max(0.001, float(window_seconds or 60.0))
        self.enabled = bool(enabled)
        self._lock = threading.Lock()
        self._hits: dict[str, deque] = {}

    def allow(self, client: str) -> tuple[bool, int]:
        if not self.enabled or self.max_calls <= 0:
            return True, 0
        key = client or "unknown"
        now = time.monotonic()
        with self._lock:
            if len(self._hits) > 5000:
                cutoff = now - self.window_seconds
                self._hits = {k: dq for k, dq in self._hits.items() if dq and dq[-1] > cutoff}
            dq = self._hits.setdefault(key, deque())
            cutoff = now - self.window_seconds
            while dq and dq[0] <= cutoff:
                dq.popleft()
            if len(dq) >= self.max_calls:
                retry = max(1, int(self.window_seconds - (now - dq[0])) + 1)
                return False, retry
            dq.append(now)
            return True, 0


def _rate_limit_error(cfg: Config, retry_after: int) -> dict:
    return {
        "code": RATE_LIMIT_JSONRPC_CODE,
        "message": (
            f"Rate limit exceeded: at most {cfg.rate_limit_max_calls} tool calls per "
            f"{cfg.rate_limit_window_seconds:g}s per client IP. Retry in ~{retry_after}s."
        ),
        "data": {
            "code": "rate_limited",
            "retry_after_seconds": retry_after,
            "limit": cfg.rate_limit_max_calls,
            "window_seconds": cfg.rate_limit_window_seconds,
        },
    }


def _quota_error(cfg: Config, quota_state: dict) -> dict:
    return {
        "code": QUOTA_JSONRPC_CODE,
        "message": (
            f"Free daily quota exceeded: {quota_state['limit']} free tool call(s) per client key per UTC day. "
            f"The quota resets at {quota_state['resets_at']}."
        ),
        "data": {
            "code": "free_quota_exceeded",
            "limit": quota_state["limit"],
            "used": quota_state["used"],
            "remaining": 0,
            "resets_at": quota_state["resets_at"],
            "retry_after_seconds": quota_state["retry_after_seconds"],
            "upgrade_mode": UPGRADE_MODE,
            "note": "This server is free. There are no paid plans or checkout links.",
        },
    }


def _quota_headers(quota_state: dict | None) -> dict:
    if not quota_state:
        return {}
    h = {"X-Free-Quota-Limit": str(quota_state.get("limit", "")),
         "X-Free-Quota-Used": str(quota_state.get("used", "")),
         "X-Free-Quota-Reset": str(quota_state.get("resets_at", ""))}
    if quota_state.get("remaining") is not None:
        h["X-Free-Quota-Remaining"] = str(quota_state["remaining"])
    return h


def build_free_plan(cfg: Config) -> dict:
    return {
        "free_calls_per_day": cfg.free_calls_per_day,
        "reset": "UTC midnight",
        "auth": "none",
        "api_key_required": False,
        "client_key": "X-Client-Key header, else first X-Forwarded-For IP, else socket IP",
        "upgrade_mode": UPGRADE_MODE,
        "paid_plans": False,
        "checkout_links": False,
        "note": (
            f"First {cfg.free_calls_per_day} tool call(s) per client key per UTC day are free; "
            "no auth, no API key, no billing. This server is free — there are no paid plans or checkout links."
        ),
    }


# --------------------------------------------------------------------------- #
# Tool definitions (MCP tools/list)
# --------------------------------------------------------------------------- #

_OUTPUT_SCHEMA = {
    "type": "object",
    "properties": {
        "status": {"type": "string", "enum": ["ok", "error"]},
        "tool": {"type": "string"},
        "query": {"type": ["string", "null"]},
        "total_matches": {"type": "integer"},
        "returned": {"type": "integer"},
        "loose_match": {"type": "boolean"},
        "results": {"type": "array", "items": {"type": "object"}},
        "error": {"type": "object"},
    },
    "required": ["status"],
    "additionalProperties": True,
}

_SEARCH_GAMES_SCHEMA = {
    "type": "object",
    "description": (
        "Search the AI Game Atlas catalog of 258 verified AI-native or AI-disclosed indie games "
        "(Steam 148, itch.io 63, Browser 20, Mobile 12, Roblox 10, YouTube 5). Returns each game's "
        "verified link, platform, pricing, year, summary (EN/KO), AI-use types, the store's own "
        "AI disclosure excerpt (where captured) and tags."
    ),
    "additionalProperties": False,
    "required": ["query"],
    "properties": {
        "query": {
            "type": "string",
            "description": (
                "Keywords describing the game (title, genre, AI use, mechanic, developer). "
                "Use \"*\" (or an empty string) to browse with filters only."
            ),
            "examples": ["horror", "AI companion", "Roblox", "visual novel"],
        },
        "platform": {
            "type": "string",
            "enum": list(atlas.PLATFORM_ORDER),
            "description": "Optional platform filter. Aliases such as steam, itch, web, yt are accepted.",
            "examples": ["Steam", "itch.io", "Roblox"],
        },
        "pricing": {
            "type": "string",
            "enum": list(atlas.PRICING_ORDER),
            "description": "Optional pricing filter: free, freemium, paid, open_source.",
            "examples": ["free", "paid"],
        },
        "year": {
            "type": "integer",
            "description": "Optional release year filter (available years: 2019, 2023, 2024, 2025, 2026).",
            "examples": [2026],
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Maximum results to return (1-50, default 10).",
        },
    },
}

_SEARCH_PROMPTS_SCHEMA = {
    "type": "object",
    "description": (
        "Search 105 original, commercial-safe game-development prompt templates across 10 top x 6 sub "
        "categories. free_sample=true items return the FULL prompt_en + negative_rules + variables. "
        "Paid items return a 2-line preview and the listed price only (status: Coming soon — no "
        "purchase link). Filter by category, target model, art style, or free_only."
    ),
    "additionalProperties": False,
    "required": ["query"],
    "properties": {
        "query": {
            "type": "string",
            "description": (
                "Keywords describing the asset/prompt you need (e.g. 'frost nova', 'pixel spritesheet', "
                "'steam capsule', 'boss theme'). Use \"*\" (or an empty string) to browse with filters only."
            ),
            "examples": ["frost nova", "pixel spritesheet", "steam capsule"],
        },
        "category": {
            "type": "string",
            "description": (
                "Optional category filter: a top category id (vfx, characters, items, world, ui, "
                "textures-3d, code, design, audio, marketing), a subcategory id (e.g. skill-impact), "
                "or a dataset category (e.g. vfx_skill_effect)."
            ),
            "examples": ["vfx", "characters", "skill-impact"],
        },
        "model": {
            "type": "string",
            "description": (
                "Optional target-model filter: gpt-image-2, midjourney, flux, nano-banana, claude, codex, "
                "gemini, gpt-astra, suno, udio, krea, qwen-image, elevenlabs-sfx, elevenlabs-voice, seedream."
            ),
            "examples": ["gpt-image-2", "midjourney", "claude"],
        },
        "art_style": {
            "type": "string",
            "enum": list(atlas.ART_STYLE_ORDER),
            "description": "Optional art-style filter from the prompt taxonomy.",
            "examples": ["pixel", "stylized_3d", "dark_fantasy"],
        },
        "free_only": {
            "type": "boolean",
            "default": False,
            "description": "When true, return only the 10 free-sample prompts that include the full prompt body.",
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Maximum results to return (1-50, default 10).",
        },
    },
}

_LIST_CATEGORIES_SCHEMA = {
    "type": "object",
    "description": (
        "List the prompt taxonomy: 10 top categories x 6 subcategories = 60 categories, with prompt "
        "counts, free-sample ids and search keywords. Optionally pass top_category to get one top "
        "category with its 6 subcategories."
    ),
    "additionalProperties": False,
    "properties": {
        "top_category": {
            "type": "string",
            "description": (
                "Optional top category id (vfx, characters, items, world, ui, textures-3d, code, design, "
                "audio, marketing) or a subcategory id to return its parent top category."
            ),
            "examples": ["vfx", "characters", "audio"],
        }
    },
}

_BUILD_RESOURCES_SCHEMA = {
    "type": "object",
    "description": (
        "Search the Build Your Own shelf of 64 verified resources: AI game platforms (14), dev "
        "toolkits & hubs (16), asset stores & packs (18) and YouTube creators (16). Returns verified "
        "links, pricing, summaries (EN/KO) and who each resource is best for."
    ),
    "additionalProperties": False,
    "properties": {
        "category": {
            "type": "string",
            "enum": list(atlas.RESOURCE_CATEGORY_ORDER),
            "description": "Optional resource category: ai_platforms, tools, assets, creators.",
            "examples": ["ai_platforms", "tools", "assets", "creators"],
        },
        "query": {
            "type": "string",
            "description": "Optional keywords (name, engine, AI tool, learning topic). Omit to list featured resources.",
            "examples": ["godot", "pixel art", "3D assets"],
        },
        "limit": {
            "type": "integer",
            "minimum": 1,
            "maximum": 50,
            "default": 10,
            "description": "Maximum results to return (1-50, default 10).",
        },
    },
}

TOOLS = [
    {
        "name": "search_ai_indie_games",
        "description": (
            "Search 258 verified AI-native or AI-disclosed indie games from the AI Game Atlas catalog "
            "(Steam 148, itch.io 63, Browser 20, Mobile 12, Roblox 10, YouTube 5). Filter by platform "
            "(Steam, itch.io, Mobile, Roblox, Browser, YouTube), pricing (free, freemium, paid, "
            "open_source) and year. Each result returns the verified link, platform, pricing, year, "
            "summary (EN/KO), best-for line, AI-use types (AI-Text, AI-Art, AI-Code, AI-Live, ...), "
            "the store page's own ai_disclosure_excerpt where captured (230 of 258; disclosure_captured "
            "=false means no excerpt was recorded, not that the game hides AI use) and tags. "
            "When to call: 'find AI-made horror games on Steam', 'free AI Roblox games', 'new 2026 AI "
            "indie games', 'which games use AI voice?'. "
            "Args: query (string; use '*' to browse with filters only), platform?, pricing?, year?, "
            "limit (1-50, default 10). Returns total_matches, returned, loose_match and results[]. "
            "Deterministic keyword ranking, read-only, no LLM, no network; free 20 tool calls per "
            "client key per UTC day."
        ),
        "inputSchema": _SEARCH_GAMES_SCHEMA,
        "outputSchema": _OUTPUT_SCHEMA,
        "annotations": {
            "title": "Search AI Indie Games (258 verified titles)",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "search_game_prompts",
        "description": (
            "Search 105 original, commercial-safe game-development prompt templates (VFX, characters, "
            "items, world tilesets, UI/HUD, 3D textures, code/shaders, game design, audio/BGM/SFX, "
            "store & marketing art). Free-sample prompts (free_sample=true, 10 of 105) return the FULL "
            "English prompt_en, negative_rules and variables, ready to paste. Paid prompts return only "
            "a 2-line preview, the listed single/pack price and status 'Coming soon' — checkout is not "
            "live and there is no purchase link. Filter by category (top id, sub id or dataset category), "
            "model (gpt-image-2, midjourney, flux, nano-banana, claude, codex, gemini, suno, ...), "
            "art_style (pixel, anime, semi_realistic, stylized_3d, low_poly, dark_fantasy, casual, "
            "flat_vector, realistic, n/a) and free_only. "
            "When to call: 'give me a free frost nova VFX prompt', 'pixel tileset prompt for GPT Image', "
            "'Steam capsule prompt', 'game boss music prompt'. "
            "Args: query (string; use '*' to browse with filters only), category?, model?, art_style?, "
            "free_only? (bool), limit (1-50, default 10). Returns total_matches, returned, loose_match, "
            "results[] and honest_notes. Deterministic, read-only, no LLM, no network; free 20 tool "
            "calls per client key per UTC day."
        ),
        "inputSchema": _SEARCH_PROMPTS_SCHEMA,
        "outputSchema": _OUTPUT_SCHEMA,
        "annotations": {
            "title": "Search Game Prompts (105 templates, 10 free samples)",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "list_prompt_categories",
        "description": (
            "List the game-prompt taxonomy: 10 top categories (vfx, characters, items, world, ui, "
            "textures-3d, code, design, audio, marketing) x 6 subcategories = 60 categories, with "
            "prompt counts, free-sample ids, search keywords and Korean descriptions. Optionally pass "
            "top_category (top id, slug, title or subcategory id) to get one top category with its 6 "
            "subcategories. When to call: 'what prompt categories exist?', 'VFX 카테고리 구성 보여줘', "
            "'which categories have free samples?'. "
            "Args: top_category? (string). Returns total_top_categories, total_subcategories, "
            "total_prompts, free_samples, cross_tagged_prompts, top_categories[]. "
            "Deterministic, read-only; free 20 tool calls per client key per UTC day."
        ),
        "inputSchema": _LIST_CATEGORIES_SCHEMA,
        "outputSchema": _OUTPUT_SCHEMA,
        "annotations": {
            "title": "List Prompt Categories (10 x 6 = 60)",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
    {
        "name": "get_build_resources",
        "description": (
            "Search the Build Your Own shelf of 64 verified resources from the AI Game Atlas catalog: "
            "AI game platforms (14), dev toolkits & hubs (16), asset stores & packs (18) and YouTube "
            "creators (16). Filter by category (ai_platforms, tools, assets, creators) and/or keywords. "
            "Each result returns the verified link, category, pricing, summaries (EN/KO), best-for "
            "line, tags and featured flag. "
            "When to call: 'what AI tools make games from prompts?', 'best free 3D asset stores', "
            "'Godot learning YouTube channels', 'game dev toolkits'. "
            "Args: category? (ai_platforms|tools|assets|creators), query? (optional), limit (1-50, "
            "default 10). Returns total_matches, returned, loose_match, results[]. Deterministic, "
            "read-only, no LLM, no network; free 20 tool calls per client key per UTC day."
        ),
        "inputSchema": _BUILD_RESOURCES_SCHEMA,
        "outputSchema": _OUTPUT_SCHEMA,
        "annotations": {
            "title": "Get Build Resources (64 platforms, tools, assets, creators)",
            "readOnlyHint": True,
            "destructiveHint": False,
            "idempotentHint": True,
            "openWorldHint": False,
        },
    },
]

TOOL_BY_NAME = {t["name"]: t for t in TOOLS}


# --------------------------------------------------------------------------- #
# llms.txt / server card / OpenAPI / index HTML
# --------------------------------------------------------------------------- #

def build_llms_txt(cfg: Config) -> str:
    free = build_free_plan(cfg)
    ds = atlas.dataset_summary()
    return f"""# PlayForge — AI Game Atlas MCP ({SERVICE_NAME})

PlayForge (planned site: {SITE_URL}) — free, deterministic, read-only data for AI-made indie games and game-development prompts — for ChatGPT, Claude, Cursor, Gemini CLI and any MCP client. 322 verified catalog links (258 AI indie games + 64 Build Your Own resources) and 105 original game prompts across 10 top x 6 sub = 60 categories. Python stdlib only; no LLM, no external API calls, no network. No personal data is collected or stored.

## Endpoints
- MCP (Streamable HTTP, JSON-RPC 2.0, stateless): POST /mcp
- Health: GET /health
- Server card: GET /.well-known/mcp/server-card.json
- OpenAPI 3.1 (ChatGPT Custom GPT Actions): GET /openapi.json
- REST mirror of the tools (POST JSON body or GET query string): /api/search_ai_indie_games, /api/search_game_prompts, /api/list_prompt_categories, /api/get_build_resources
- Transport: streamable-http (stateless), CORS enabled (Access-Control-Allow-Origin: *)
- Auth: none — free {free['free_calls_per_day']} tool calls per client key per UTC day (client key = X-Client-Key header, else first X-Forwarded-For IP, else socket IP); no paid plans, no checkout links (UPGRADE_MODE=off)

## Dataset
- Games: {ds['games']} verified AI-native or AI-disclosed indie games (Steam {ds['platform_counts'].get('Steam', 0)}, itch.io {ds['platform_counts'].get('itch.io', 0)}, Browser {ds['platform_counts'].get('Browser', 0)}, Mobile {ds['platform_counts'].get('Mobile', 0)}, Roblox {ds['platform_counts'].get('Roblox', 0)}, YouTube {ds['platform_counts'].get('YouTube', 0)}); {ds['games_with_disclosure_excerpt']} carry the store page's own AI disclosure excerpt.
- Prompts: {ds['prompts']} original, commercial-safe prompt templates — {ds['free_sample_prompts']} free samples (full prompt + negative rules) and {ds['paid_prompts']} paid prompts (2-line preview + listed price, status "Coming soon"; paid prompt bodies are NOT included).
- Categories: {ds['prompt_top_categories']} top x 6 sub = {ds['prompt_subcategories']} categories.
- Build Your Own: {ds['resources']} resources (AI game platforms 14, dev toolkits & hubs 16, asset stores & packs 18, YouTube creators 16).
- Verified date: {ds['verified_date']}.

## Tools

### search_ai_indie_games — Search AI Indie Games (258 verified titles)
Arguments: query (string, required; use "*" or "" to browse with filters only); optional platform (Steam|itch.io|Mobile|Roblox|Browser|YouTube); pricing (free|freemium|paid|open_source); year (integer); limit (1-50, default 10).
Returns: status, tool, query, filters, dataset{{total_games, platform_counts, pricing_counts, verified_date}}, total_matches, returned, loose_match, results[{{id, title, url, platform, pricing, year, developer, summary_en, summary_ko, best_for_en, best_for_ko, ai_use_types, ai_disclosure_excerpt, disclosure_captured, tags, steam_appid, source_type, featured, verified_date}}], honest_notes.
Notes: url is the verified store/official link. ai_disclosure_excerpt is the store's own AI disclosure text where captured (230 of 258); disclosure_captured=false means no excerpt was recorded for that entry — not that AI use is hidden.

### search_game_prompts — Search Game Prompts (105 templates, 10 free samples)
Arguments: query (string, required; "*" or "" to browse); optional category (top id: vfx|characters|items|world|ui|textures-3d|code|design|audio|marketing; sub id e.g. skill-impact; or dataset category e.g. vfx_skill_effect); model (gpt-image-2|midjourney|flux|nano-banana|claude|codex|gemini|gpt-astra|suno|udio|krea|qwen-image|elevenlabs-sfx|elevenlabs-voice|seedream); art_style (pixel|anime|semi_realistic|stylized_3d|low_poly|dark_fantasy|casual|flat_vector|realistic|n/a); free_only (boolean); limit (1-50, default 10).
Returns: status, tool, query, filters, dataset{{total_prompts, free_samples, paid_prompts, checkout_status, paid_prompt_bodies_included, verified_date}}, total_matches, returned, loose_match, results[], honest_notes.
- free_sample=true result: id, title_en, title_ko, status "free_sample", free_sample true, category{{top, top_title_en, top_title_ko, sub, sub_title_en, sub_title_ko, dataset_category}}, prompt_en (full), negative_rules[], variables[], target_models[], model_groups[], art_style, media_type, modality, aspect_ratio, suggested_resolution, engine_hint[], tags[], license_note, commercial_use, source_type, prompt_words, prompt_chars, verified_date.
- paid result: id, title_en, title_ko, status "Coming soon", free_sample false, category{{...}}, preview_lines[2], preview_note, purchase_status "coming_soon", price{{currency, single_usd, pack{{id, title_en, title_ko, price_usd}}, mega_bundle_usd}}, target_models[], model_groups[], art_style, media_type, modality, aspect_ratio, suggested_resolution, engine_hint[], tags[], license_note, commercial_use, source_type, prompt_words, prompt_chars, verified_date.
Paid prompts never include the prompt body, negative rules or variables. There is no purchase link.

### list_prompt_categories — List Prompt Categories (10 x 6 = 60)
Arguments: optional top_category (top id, slug, title, or a subcategory id to return its parent top category).
Returns: status, tool, top_category, matched_subcategory, total_top_categories, total_subcategories, total_prompts, free_samples, returned_top_categories, cross_tagged_prompts, checkout_status, top_categories[{{id, slug, title_en, title_ko, tagline_ko, description_ko, icon, color, dataset_category, prompt_count, free_sample_count, subcategories[{{id, slug, title_en, title_ko, description_ko, search_keywords[], prompt_count, free_sample_count, free_sample_ids[], seed_prompt_ids_count}}]}}], honest_notes.

### get_build_resources — Get Build Resources (64 platforms, tools, assets, creators)
Arguments: optional category (ai_platforms|tools|assets|creators); optional query (string); limit (1-50, default 10).
Returns: status, tool, query, filters, dataset{{total_resources, category_counts, verified_date}}, total_matches, returned, loose_match, results[{{id, title, url, category, category_name_en, category_name_ko, summary_en, summary_ko, best_for_en, best_for_ko, pricing, tags, source_type, featured, verified_date}}], honest_notes.

## Common conventions
- Every tool result has "status": "ok" or "status": "error" (with error{{code, message, field?, valid_values?}}).
- Query matching: all query words must match (AND) across title, tags, AI-use types, summaries and category names; when nothing matches every word, the server falls back to any-word matches and sets loose_match=true.
- Ranking is deterministic keyword scoring — not an LLM judgement. Same input -> byte-identical output.
- limit is clamped to 1-50 (default 10). total_matches tells you how many matched before the limit.
- Errors (HTTP /api/*): 400 invalid arguments; 429 free quota exceeded or rate limited; 413 body too large; 404 unknown path/tool.
- MCP errors: JSON-RPC -32029 rate limited, -32030 free_quota_exceeded (with data.resets_at and data.retry_after_seconds), -32601 method not found, -32602 invalid params, -32700 parse error.

## Free plan (no auth, no API key, no billing)
- Free quota: {free['free_calls_per_day']} tool calls per client key per UTC day (X-Client-Key header, else first X-Forwarded-For IP, else socket IP). Quota exceeded -> HTTP 429, JSON-RPC error code -32030, data.code "free_quota_exceeded" with resets_at and retry_after_seconds.
- upgrade_mode: "off" — there are no paid plans, checkout links or payment buttons.
- Rate limit: tools/call and /api/* {cfg.rate_limit_max_calls} calls per {cfg.rate_limit_window_seconds:g}s per client IP (HTTP 429, JSON-RPC error code -32029). initialize, tools/list, /health, /llms.txt, /openapi.json and the server card are never rate limited.
- Personal data: none collected. No accounts, cookies or tracking. Client IP / X-Client-Key is used in memory only for quota counting (UTC day) and is not persisted.

## Examples
curl -s https://ai-game-atlas-mcp.onrender.com/health

curl -s -X POST https://ai-game-atlas-mcp.onrender.com/mcp -H 'Content-Type: application/json' \\
  -d '{{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{{"name":"search_ai_indie_games","arguments":{{"query":"AI companion","platform":"Steam","limit":3}}}}}}'

curl -s -X POST https://ai-game-atlas-mcp.onrender.com/api/search_game_prompts -H 'Content-Type: application/json' \\
  -d '{{"query":"frost nova","free_only":false,"limit":3}}'

curl -s "https://ai-game-atlas-mcp.onrender.com/api/list_prompt_categories?top_category=vfx"

## Links
- PlayForge (planned site): {SITE_URL}
- GitHub: {REPO_URL}
- MCPlix Tool Hub: {TOOL_HUB_URL}
"""


def build_server_card(cfg: Config) -> dict:
    free = build_free_plan(cfg)
    return {
        "name": SERVICE_NAME,
        "brand": BRAND,
        "title": BRAND_FULL,
        "version": SERVICE_VERSION,
        "agent_v": AGENT_V,
        "description": (
            "PlayForge — free, deterministic data for AI-made indie games and game-development prompts: 258 verified "
            "AI indie games (with the store's own AI disclosure excerpt), 105 original game prompts "
            "(10 free full samples; paid prompts show a 2-line preview and 'Coming soon' price only), "
            "60 prompt categories and 64 Build Your Own platforms, toolkits, assets and creators."
        ),
        "transport": "streamable-http",
        "endpoint": "/mcp",
        "auth": "none",
        "cors": True,
        "tools": [
            {
                "name": t["name"],
                "title": t["annotations"]["title"],
                "description": t["description"],
                "annotations": dict(t["annotations"]),
            }
            for t in TOOLS
        ],
        "discovery": {
            "llms_txt": "/llms.txt",
            "server_card": "/.well-known/mcp/server-card.json",
            "openapi": "/openapi.json",
            "health": "/health",
            "api_base": "/api",
        },
        "dataset": atlas.dataset_summary(),
        "free_plan": free,
        "rate_limit": {
            "enabled": cfg.rate_limit_enabled,
            "max_calls": cfg.rate_limit_max_calls,
            "window_seconds": cfg.rate_limit_window_seconds,
            "applies_to": "POST /mcp tools/call and /api/* only",
        },
        "links": {
            "website": SITE_URL,
            "website_note": "PlayForge site is planned (not live yet).",
            "github": REPO_URL,
            "tool_hub": TOOL_HUB_URL,
        },
    }


_OPENAPI_DESCRIPTIONS = {
    "search_ai_indie_games": "Search 258 verified AI-native or AI-disclosed indie games (Steam, itch.io, Mobile, Roblox, Browser, YouTube). Returns verified links, platform, pricing, AI-use types, the store's own AI disclosure excerpt and tags.",
    "search_game_prompts": "Search 105 original game-development prompt templates. free_sample=true returns the full prompt_en + negative_rules; paid prompts return a 2-line preview and listed price only (Coming soon).",
    "list_prompt_categories": "List the prompt taxonomy: 10 top categories x 6 subcategories = 60 categories with prompt counts, free-sample ids and search keywords.",
    "get_build_resources": "Search 64 Build Your Own resources: AI game platforms, dev toolkits & hubs, asset stores & packs and YouTube creators.",
}


def build_openapi(cfg: Config, base_url: str) -> dict:
    paths = {}
    schemas = {}
    for t in TOOLS:
        name = t["name"]
        schema = json.loads(json.dumps(t["inputSchema"]))
        schema.pop("description", None)
        schemas[name + "_Request"] = schema
        paths[f"/api/{name}"] = {
            "post": {
                "operationId": name,
                "summary": t["annotations"]["title"],
                "description": _OPENAPI_DESCRIPTIONS[name],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": {"$ref": f"#/components/schemas/{name}_Request"}}},
                },
                "responses": {
                    "200": {
                        "description": "Tool result JSON (status ok or error).",
                        "content": {"application/json": {"schema": {"type": "object", "additionalProperties": True}}},
                    },
                    "400": {"description": "Invalid arguments (status=error)."},
                    "429": {"description": "Free daily quota exceeded or rate limited."},
                },
                "x-openai-isConsequential": False,
            }
        }
    return {
        "openapi": "3.1.0",
        "info": {
            "title": "PlayForge — AI Game Atlas MCP — REST Actions",
            "version": SERVICE_VERSION,
            "description": (
                f"PlayForge — free, deterministic, read-only data for AI-made indie games and game-development prompts: "
                f"258 verified AI indie games, 105 original game prompts (10 free full samples; paid prompts "
                f"preview only, Coming soon), 60 prompt categories and 64 Build Your Own resources. "
                f"No auth. Free {cfg.free_calls_per_day} calls per client key per UTC day. No purchase links."
            ),
        },
        "servers": [{"url": base_url}],
        "externalDocs": {"description": "PlayForge (planned site)", "url": SITE_URL},
        "paths": paths,
        "components": {"schemas": schemas},
        "security": [],
    }


def build_index_html(cfg: Config, base_url: str) -> str:
    free = build_free_plan(cfg)
    ds = atlas.dataset_summary()
    rows = "".join(
        f"<tr><td><code>{t['name']}</code></td><td>{t['annotations']['title']}</td></tr>" for t in TOOLS
    )
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PlayForge — AI Game Atlas MCP</title>
<style>
  body {{ font-family: ui-sans-serif, system-ui, -apple-system, "Segoe UI", sans-serif; background:#f6f8fc; color:#0d1b3a; margin:0; padding:40px 20px; line-height:1.55; }}
  main {{ max-width: 880px; margin: 0 auto; background:#ffffff; border:1px solid #d8e1f2; border-radius:18px; padding:34px 36px; box-shadow:0 10px 30px rgba(22,58,130,.06); }}
  h1 {{ margin:0 0 6px; font-size:28px; letter-spacing:-.02em; color:#0b2a6b; }}
  .sub {{ color:#4a5b7d; margin:0 0 22px; }}
  code, pre {{ font-family: ui-monospace, SFMono-Regular, Menlo, monospace; }}
  pre {{ background:#0d1b3a; color:#e8eefb; border-radius:12px; padding:14px 16px; overflow:auto; font-size:13px; }}
  table {{ width:100%; border-collapse:collapse; margin:14px 0 22px; }}
  td, th {{ text-align:left; padding:9px 10px; border-bottom:1px solid #e3e9f5; font-size:14px; }}
  a {{ color:#1d4ed8; }}
  .pill {{ display:inline-block; background:#e8efff; color:#12358a; border-radius:999px; padding:2px 10px; font-size:12px; margin:0 6px 6px 0; }}
</style>
</head>
<body>
<main>
  <h1>PlayForge <span style="font-weight:600;color:#4a5b7d">— AI Game Atlas MCP</span></h1>
  <p class="sub">Free, deterministic, read-only data for AI-made indie games and game-development prompts. Part of PlayForge (planned site: <a href="{SITE_URL}">{SITE_URL}</a>).</p>
  <p><span class="pill">{ds['games']} AI indie games</span><span class="pill">{ds['prompts']} game prompts ({ds['free_sample_prompts']} free samples)</span><span class="pill">{ds['prompt_subcategories']} prompt categories</span><span class="pill">{ds['resources']} Build Your Own resources</span><span class="pill">free {free['free_calls_per_day']} calls / day / client key (UTC)</span><span class="pill">no auth</span><span class="pill">no paid plans</span></p>
  <h2>Tools</h2>
  <table><tr><th>Tool</th><th>What it does</th></tr>{rows}</table>
  <h2>Endpoints</h2>
  <ul>
    <li><code>POST /mcp</code> — MCP JSON-RPC 2.0 (initialize, ping, tools/list, tools/call) · stateless · CORS <code>*</code></li>
    <li><code>GET /openapi.json</code> — OpenAPI 3.1 schema for ChatGPT Custom GPT Actions</li>
    <li><code>POST /api/{{tool}}</code> — REST mirror of the 4 tools</li>
    <li><code>GET /health</code> — health check</li>
    <li><code>GET /llms.txt</code> — plain-text guide for AI agents</li>
    <li><code>GET /.well-known/mcp/server-card.json</code> — MCP server card</li>
  </ul>
  <h2>Quick ping</h2>
  <pre>curl -s {base_url}/health

curl -s -X POST {base_url}/mcp -H 'Content-Type: application/json' \\
  -d '{{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{{"name":"search_ai_indie_games","arguments":{{"query":"AI companion","platform":"Steam","limit":3}}}}}}'</pre>
  <p>More: <a href="/llms.txt">/llms.txt</a> · <a href="/openapi.json">/openapi.json</a> · <a href="/.well-known/mcp/server-card.json">server card</a> · <a href="{REPO_URL}">GitHub</a> · <a href="{SITE_URL}">PlayForge (planned site)</a> · <a href="{TOOL_HUB_URL}">MCPlix Tool Hub</a></p>
</main>
</body>
</html>
"""


# --------------------------------------------------------------------------- #
# HTTP handler
# --------------------------------------------------------------------------- #

def mcp_tool_result(payload: dict) -> dict:
    return {
        "content": [{"type": "text", "text": json.dumps(payload, ensure_ascii=False, default=str)}],
        "structuredContent": payload,
        "isError": payload.get("status") == "error",
    }


CORS_HEADERS = {
    "Access-Control-Allow-Origin": "*",
    "Access-Control-Allow-Methods": "GET, POST, OPTIONS, DELETE",
    "Access-Control-Allow-Headers": "Content-Type, Accept, Mcp-Session-Id, Mcp-Protocol-Version, X-Client-Key, X-Correlation-ID, Authorization",
    "Access-Control-Max-Age": "86400",
    "Access-Control-Expose-Headers": "Retry-After, MCP-Protocol-Version, X-Free-Quota-Limit, X-Free-Quota-Remaining, X-Free-Quota-Used, X-Free-Quota-Reset",
}


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 30

    # --- helpers ---------------------------------------------------------

    @property
    def cfg(self) -> Config:
        return self.server.cfg  # type: ignore[attr-defined]

    def _base_url(self) -> str:
        if self.cfg.public_base_url:
            return self.cfg.public_base_url
        host = self.headers.get("Host") or f"localhost:{self.cfg.port}"
        proto = (self.headers.get("X-Forwarded-Proto") or "").split(",")[0].strip() or "http"
        return f"{proto}://{host}"

    def _send(self, status: int, body: bytes, content_type: str | None = "application/json",
              extra_headers: dict | None = None) -> None:
        self.send_response(status)
        if content_type:
            self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        for k, v in CORS_HEADERS.items():
            self.send_header(k, v)
        for k, v in (extra_headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        if body and self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, obj, extra_headers: dict | None = None) -> None:
        body = json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8")
        self._send(status, body, "application/json; charset=utf-8", extra_headers)

    def _read_body(self) -> tuple[bytes | None, int]:
        te = (self.headers.get("Transfer-Encoding") or "").lower()
        if "chunked" in te:
            chunks: list[bytes] = []
            total = 0
            try:
                while True:
                    line = self.rfile.readline(1024)
                    if not line:
                        break
                    size = int(line.split(b";", 1)[0].strip(), 16)
                    if size == 0:
                        self.rfile.readline(1024)
                        break
                    if total + size > self.cfg.max_request_bytes:
                        return None, 413
                    chunks.append(self.rfile.read(size))
                    total += size
                    self.rfile.read(2)
            except (ValueError, OSError):
                return None, 400
            return b"".join(chunks), 200
        raw_len = self.headers.get("Content-Length")
        try:
            length = int(raw_len) if raw_len is not None else 0
        except ValueError:
            return None, 400
        if length < 0:
            return None, 400
        if length > self.cfg.max_request_bytes:
            return None, 413
        if length == 0:
            return b"", 200
        body = self.rfile.read(length)
        if len(body) != length:
            return None, 400
        return body, 200

    def _client_ip(self) -> str:
        xff = self.headers.get("X-Forwarded-For")
        if xff:
            first = xff.split(",")[0].strip()
            if first:
                return first
        return self.client_address[0] if self.client_address else "unknown"

    def _client_key(self) -> str:
        header = self.headers.get("X-Client-Key")
        if header and header.strip():
            return "key:" + header.strip()[:64]
        return "ip:" + self._client_ip()

    def _protocol_version(self) -> str:
        pv = self.headers.get("MCP-Protocol-Version")
        if pv and pv.strip() in PROTOCOL_VERSIONS:
            return pv.strip()
        return PROTOCOL_DEFAULT

    # --- HTTP verbs ------------------------------------------------------

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"")

    def do_HEAD(self) -> None:  # noqa: N802
        self.do_GET()

    def do_GET(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        if path == "/llms.txt":
            self._send(200, build_llms_txt(self.cfg).encode("utf-8"), "text/plain; charset=utf-8")
            return
        if path == "/.well-known/mcp/server-card.json":
            self._json(200, build_server_card(self.cfg))
            return
        if path == "/openapi.json":
            self._json(200, build_openapi(self.cfg, self._base_url()))
            return
        if path == "/robots.txt":
            self._send(200, b"User-agent: *\nAllow: /\n", "text/plain; charset=utf-8")
            return
        if path == "/favicon.ico":
            self._send(204, b"")
            return
        if path == "/health":
            self._json(200, {
                "status": "ok",
                "service": SERVICE_NAME,
                "service_version": SERVICE_VERSION,
                "server_version": SERVER_VERSION,
                "transport": "streamable-http",
                "auth": "none",
                "cors": True,
                "dataset": atlas.dataset_summary(),
                "tools": TOOL_NAMES,
                "endpoints": {
                    "mcp": "/mcp", "health": "/health", "llms_txt": "/llms.txt",
                    "server_card": "/.well-known/mcp/server-card.json", "openapi": "/openapi.json",
                    "api": "/api/{tool}",
                },
                "max_request_bytes": self.cfg.max_request_bytes,
                "free_calls_per_day": self.cfg.free_calls_per_day,
                "upgrade_mode": UPGRADE_MODE,
                "paid_plans": False,
                "checkout_links": False,
                "rate_limit_enabled": self.cfg.rate_limit_enabled,
                "rate_limit_max_calls": self.cfg.rate_limit_max_calls,
                "rate_limit_window_seconds": self.cfg.rate_limit_window_seconds,
                "agent_v": AGENT_V,
                "annotations": True,
                "output_schema": True,
                "time": datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
            })
            return
        if path.startswith("/api/"):
            tool = path[5:].strip("/")
            if tool not in TOOL_NAMES:
                self._json(404, {"status": "error", "error": {"code": "unknown_tool",
                                                                "message": f"Unknown tool {tool!r}. Available tools: {', '.join(TOOL_NAMES)}.",
                                                                "valid_values": TOOL_NAMES}})
                return
            args = {}
            query = urlsplit(self.path).query
            for k, vals in parse_qs(query, keep_blank_values=True).items():
                if vals:
                    args[k] = vals[-1]
            self._api_call(tool, args)
            return
        if path in ("/", ""):
            accept = (self.headers.get("Accept") or "").lower()
            query = self.path.split("?", 1)[1] if "?" in self.path else ""
            wants_json = ("application/json" in accept and "text/html" not in accept) or "format=json" in query
            if wants_json:
                self._json(200, self._service_info())
            else:
                self._send(200, build_index_html(self.cfg, self._base_url()).encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/mcp":
            self._json(200, self._service_info())
            return
        self._send(404, b"not found", "text/plain; charset=utf-8")

    def _service_info(self) -> dict:
        return {
            "service": SERVICE_NAME,
            "brand": BRAND,
            "website": SITE_URL,
            "service_version": SERVICE_VERSION,
            "transport": "HTTP POST JSON-RPC 2.0 (MCP, streamable-http, stateless)",
            "endpoints": {
                "mcp": "POST /mcp",
                "health": "GET /health",
                "llms_txt": "GET /llms.txt",
                "server_card": "GET /.well-known/mcp/server-card.json",
                "openapi": "GET /openapi.json",
                "api": "POST /api/{tool} or GET /api/{tool}?query=...",
            },
            "tools": TOOL_NAMES,
            "dataset": atlas.dataset_summary(),
            "free_plan": build_free_plan(self.cfg),
            "cors": True,
        }

    def do_DELETE(self) -> None:  # noqa: N802
        self._send(204, b"")

    # --- /api/* REST mirror ----------------------------------------------

    def _api_call(self, tool: str, args: dict) -> None:
        allowed, retry_after = self.server.limiter.allow(self._client_ip())  # type: ignore[attr-defined]
        if not allowed:
            self._json(429, {
                "status": "error", "tool": tool,
                "error": {"code": "rate_limited",
                          "message": f"Rate limit exceeded: at most {self.cfg.rate_limit_max_calls} tool calls per {self.cfg.rate_limit_window_seconds:g}s per client IP. Retry in ~{retry_after}s.",
                          "retry_after_seconds": retry_after},
            }, {"Retry-After": str(retry_after)})
            return
        quota_state = self.server.quota.check_and_consume(self._client_key())  # type: ignore[attr-defined]
        headers = _quota_headers(quota_state)
        if not quota_state["allowed"]:
            self._json(429, {
                "status": "error", "tool": tool,
                "error": {"code": "free_quota_exceeded",
                          "message": f"Free daily quota exceeded: {quota_state['limit']} free tool call(s) per client key per UTC day. The quota resets at {quota_state['resets_at']}.",
                          "limit": quota_state["limit"], "used": quota_state["used"], "remaining": 0,
                          "resets_at": quota_state["resets_at"],
                          "retry_after_seconds": quota_state["retry_after_seconds"],
                          "note": "This server is free. There are no paid plans or checkout links."},
            }, dict(headers, **{"Retry-After": str(quota_state["retry_after_seconds"])}))
            return
        payload = atlas.call_tool(tool, args)
        status = 200 if payload.get("status") == "ok" else 400
        self._json(status, payload, headers)

    def do_POST(self) -> None:  # noqa: N802
        path = self.path.split("?", 1)[0]
        body, read_status = self._read_body()
        if body is None:
            self.close_connection = True
            if read_status == 413:
                self._json(413, {"status": "error", "error": {"code": "request_too_large",
                                                              "message": f"request body exceeds limit of {self.cfg.max_request_bytes:,} bytes"}},
                           {"Connection": "close"})
            else:
                self._json(400, {"status": "error", "error": {"code": "invalid_request_body",
                                                              "message": "could not read request body"}},
                           {"Connection": "close"})
            return

        if path.startswith("/api/"):
            tool = path[5:].strip("/")
            if tool not in TOOL_NAMES:
                self._json(404, {"status": "error", "error": {"code": "unknown_tool",
                                                                "message": f"Unknown tool {tool!r}. Available tools: {', '.join(TOOL_NAMES)}.",
                                                                "valid_values": TOOL_NAMES}})
                return
            if not body.strip():
                args = {}
            else:
                try:
                    args = json.loads(body.decode("utf-8"))
                except (ValueError, UnicodeDecodeError):
                    self._json(400, {"status": "error", "tool": tool,
                                     "error": {"code": "invalid_json", "message": "request body must be a JSON object"}})
                    return
                if not isinstance(args, dict):
                    self._json(400, {"status": "error", "tool": tool,
                                     "error": {"code": "invalid_arguments", "message": "request body must be a JSON object"}})
                    return
            self._api_call(tool, args)
            return

        if path not in ("/mcp", "/"):
            self._json(404, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32600, "message": "Invalid Request: POST to /mcp"}})
            return
        try:
            msg = json.loads(body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            self._json(400, {"jsonrpc": "2.0", "id": None,
                             "error": {"code": -32700, "message": "Parse error: body is not JSON"}})
            return
        self._extra_headers: dict = {"MCP-Protocol-Version": self._protocol_version()}
        if isinstance(msg, list):
            if not msg:
                self._json(400, {"jsonrpc": "2.0", "id": None,
                                 "error": {"code": -32600, "message": "Invalid Request: empty batch"}})
                return
            responses = [r for r in (self._jsonrpc_one(m) for m in msg) if r is not None]
            if not responses:
                self._send(202, b"", None, self._extra_headers)
            else:
                self._json(200, responses, self._extra_headers)
            return
        resp = self._jsonrpc_one(msg)
        if resp is None:
            self._send(202, b"", None, self._extra_headers)
            return
        err = resp.get("error") if isinstance(resp, dict) else None
        if isinstance(err, dict) and err.get("code") in (RATE_LIMIT_JSONRPC_CODE, QUOTA_JSONRPC_CODE):
            retry = int(((err.get("data") or {}).get("retry_after_seconds")) or 1)
            self._json(429, resp, dict(self._extra_headers, **{"Retry-After": str(retry)}))
        else:
            self._json(200, resp, self._extra_headers)

    def _jsonrpc_one(self, msg) -> dict | None:
        if not isinstance(msg, dict):
            return {"jsonrpc": "2.0", "id": None,
                    "error": {"code": -32600, "message": "Invalid Request: expected an object"}}
        has_id = "id" in msg
        rid = msg.get("id")
        method = msg.get("method")
        if not isinstance(method, str):
            return {"jsonrpc": "2.0", "id": rid if has_id else None,
                    "error": {"code": -32600, "message": "Invalid Request: method must be a string"}}
        if method.startswith("notifications/") or not has_id:
            return None
        try:
            if method == "initialize":
                client_pv = None
                params = msg.get("params")
                if isinstance(params, dict) and isinstance(params.get("protocolVersion"), str):
                    client_pv = params["protocolVersion"]
                version = client_pv if (client_pv in PROTOCOL_VERSIONS) else (client_pv or PROTOCOL_DEFAULT)
                result = {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": SERVICE_NAME, "version": SERVICE_VERSION},
                    "instructions": _INSTRUCTIONS,
                }
                self._extra_headers["MCP-Protocol-Version"] = version if isinstance(version, str) and version in PROTOCOL_VERSIONS else PROTOCOL_DEFAULT
            elif method == "ping":
                result = {}
            elif method == "tools/list":
                result = {"tools": TOOLS}
            elif method == "tools/call":
                params = msg.get("params")
                if not isinstance(params, dict) or not isinstance(params.get("name"), str):
                    return {"jsonrpc": "2.0", "id": rid,
                            "error": {"code": -32602, "message": "Invalid params: 'name' is required"}}
                tool = params["name"].rsplit("/", 1)[-1]
                args = params.get("arguments")
                if args is not None and not isinstance(args, dict):
                    return {"jsonrpc": "2.0", "id": rid,
                            "error": {"code": -32602, "message": "Invalid params: 'arguments' must be an object"}}
                if tool not in TOOL_BY_NAME:
                    return {"jsonrpc": "2.0", "id": rid,
                            "error": {"code": -32602,
                                      "message": f"Invalid params: unknown tool {tool!r}. Available tools: {', '.join(TOOL_NAMES)}.",
                                      "data": {"valid_values": TOOL_NAMES}}}
                allowed, retry_after = self.server.limiter.allow(self._client_ip())  # type: ignore[attr-defined]
                if not allowed:
                    return {"jsonrpc": "2.0", "id": rid, "error": _rate_limit_error(self.cfg, retry_after)}
                quota_state = self.server.quota.check_and_consume(self._client_key())  # type: ignore[attr-defined]
                self._extra_headers.update(_quota_headers(quota_state))
                if not quota_state["allowed"]:
                    return {"jsonrpc": "2.0", "id": rid, "error": _quota_error(self.cfg, quota_state)}
                payload = atlas.call_tool(tool, args if args is not None else {})
                result = mcp_tool_result(payload)
            else:
                return {"jsonrpc": "2.0", "id": rid,
                        "error": {"code": -32601, "message": f"Method not found: {method}"}}
        except Exception as e:  # noqa: BLE001 — defensive
            sys.stderr.write(f"internal error in {method}: {type(e).__name__}: {e}\n")
            traceback.print_exc(file=sys.stderr)
            sys.stderr.flush()
            return {"jsonrpc": "2.0", "id": rid, "error": {"code": -32603, "message": "Internal error"}}
        return {"jsonrpc": "2.0", "id": rid, "result": result}

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


class AtlasHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, cfg: Config, host: str | None = None, port: int | None = None):
        self.cfg = cfg
        self.quota = FreeDailyQuota(cfg.free_calls_per_day)
        self.limiter = SlidingWindowRateLimiter(cfg.rate_limit_max_calls, cfg.rate_limit_window_seconds, cfg.rate_limit_enabled)
        super().__init__(((host if host is not None else cfg.host), (port if port is not None else cfg.port)), Handler)


def validate_startup() -> list[str]:
    problems = []
    ds = atlas.dataset_summary()
    if ds["games"] != 258:
        problems.append(f"expected 258 games, found {ds['games']}")
    if ds["resources"] != 64:
        problems.append(f"expected 64 resources, found {ds['resources']}")
    if ds["prompts"] != 105:
        problems.append(f"expected 105 prompts, found {ds['prompts']}")
    if ds["free_sample_prompts"] != 10:
        problems.append(f"expected 10 free samples, found {ds['free_sample_prompts']}")
    if ds["prompt_top_categories"] != 10 or ds["prompt_subcategories"] != 60:
        problems.append("expected 10 top x 6 sub = 60 prompt categories")
    leaked = [p["id"] for p in atlas.PROMPT_ITEMS if not p.get("free_sample") and p.get("prompt_en")]
    if leaked:
        problems.append(f"paid prompt bodies present in snapshot: {leaked}")
    return problems


def write_static_files(cfg: Config | None = None) -> None:
    cfg = cfg or Config()
    (HERE / "llms.txt").write_text(build_llms_txt(cfg), encoding="utf-8")
    (HERE / "server-card.json").write_text(json.dumps(build_server_card(cfg), ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cfg = Config()
    if "--write-static" in argv:
        write_static_files(cfg)
        print("wrote llms.txt and server-card.json", flush=True)
        return 0
    problems = validate_startup()
    if problems:
        print("startup validation failed:", "; ".join(problems), file=sys.stderr, flush=True)
        return 1
    server = AtlasHTTPServer(cfg)
    print(f"AI Game Atlas MCP listening on http://{cfg.host}:{cfg.port} (free {cfg.free_calls_per_day}/day, UPGRADE_MODE={UPGRADE_MODE})", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
