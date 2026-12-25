#!/usr/bin/env python3
"""AI Game Atlas — deterministic search engine for the MCP server.

Pure Python standard library. No LLM, no network calls, no writes.
Data comes from the read-only snapshot in ./data/ (built by scripts/build_data.py).

Tools:
  · search_ai_indie_games(query, platform?, pricing?, year?, limit=10)
  · search_game_prompts(query, category?, model?, art_style?, free_only?, limit=10)
  · list_prompt_categories(top_category?)
  · get_build_resources(category?, query?, limit=10)
"""
from __future__ import annotations

import json
import re
import threading
from collections import OrderedDict
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

MAX_LIMIT = 50
DEFAULT_LIMIT = 10


def _load(name: str):
    with (DATA_DIR / name).open(encoding="utf-8") as f:
        return json.load(f)


GAMES = _load("games.json")
RESOURCES = _load("resources.json")
PROMPTS = _load("prompts.json")
TAXONOMY = _load("taxonomy.json")
META = _load("meta.json")

GAME_ITEMS = GAMES["items"]
RESOURCE_ITEMS = RESOURCES["items"]
PROMPT_ITEMS = PROMPTS["items"]
TOP_CATS = TAXONOMY["top_categories"]

TOP_BY_ID = {c["id"]: c for c in TOP_CATS}
SUB_BY_ID: dict[str, dict] = {}
SUB_PARENT: dict[str, str] = {}
for _c in TOP_CATS:
    for _s in _c["subcategories"]:
        SUB_BY_ID[_s["id"]] = _s
        SUB_PARENT[_s["id"]] = _c["id"]

# dataset category (prompt dataset) -> primary top category id
DATASET_TO_TOP = {
    "vfx_skill_effect": "vfx",
    "character_turnaround": "characters",
    "item_icon": "items",
    "environment_tileset": "world",
    "ui_hud_logo": "ui",
    "game_code_shader": "code",
    "design_narrative": "design",
    "audio_bgm_sfx": "audio",
    "store_marketing": "marketing",
}

# --------------------------------------------------------------------------- #
# Alias tables
# --------------------------------------------------------------------------- #

PLATFORM_ORDER = ["Steam", "itch.io", "Mobile", "Roblox", "Browser", "YouTube"]
PLATFORM_ALIASES = {
    "steam": "Steam",
    "itch": "itch.io", "itch.io": "itch.io", "itchio": "itch.io", "itch_io": "itch.io",
    "mobile": "Mobile", "android": "Mobile", "ios": "Mobile", "phone": "Mobile",
    "roblox": "Roblox",
    "browser": "Browser", "web": "Browser", "webgl": "Browser", "html5": "Browser", "html": "Browser",
    "youtube": "YouTube", "yt": "YouTube", "video": "YouTube",
}
PRICING_ORDER = ["free", "freemium", "paid", "open_source"]
PRICING_ALIASES = {
    "free": "free", "무료": "free", "f2p": "free",
    "freemium": "freemium", "free+paid": "freemium", "free-paid": "freemium",
    "paid": "paid", "유료": "paid", "premium": "paid",
    "open_source": "open_source", "open-source": "open_source", "opensource": "open_source",
    "open source": "open_source", "oss": "open_source", "오픈소스": "open_source",
}

ART_STYLE_ORDER = ["pixel", "anime", "semi_realistic", "stylized_3d", "low_poly", "dark_fantasy", "casual", "flat_vector", "realistic", "n/a"]
ART_STYLE_ALIASES = {
    "pixel": "pixel", "pixel_art": "pixel", "pixel-art": "pixel", "pixel art": "pixel", "픽셀": "pixel",
    "anime": "anime", "셀셰이드": "anime", "cel_shaded": "anime",
    "semi_realistic": "semi_realistic", "semi-realistic": "semi_realistic", "semirealistic": "semi_realistic",
    "stylized_3d": "stylized_3d", "stylized-3d": "stylized_3d", "3d": "stylized_3d", "stylized": "stylized_3d",
    "low_poly": "low_poly", "low-poly": "low_poly", "lowpoly": "low_poly",
    "dark_fantasy": "dark_fantasy", "dark-fantasy": "dark_fantasy", "darkfantasy": "dark_fantasy",
    "casual": "casual",
    "flat_vector": "flat_vector", "flat-vector": "flat_vector", "vector": "flat_vector",
    "realistic": "realistic",
    "n/a": "n/a", "na": "n/a", "none": "n/a", "n_a": "n/a", "any": "n/a",
}

MODEL_ALIASES = {
    "gpt image": "gpt-image-2", "gpt-image": "gpt-image-2", "gpt image 2": "gpt-image-2",
    "gpt-image-2": "gpt-image-2", "dall-e": "gpt-image-2", "dalle": "gpt-image-2",
    "midjourney": "midjourney", "mj": "midjourney",
    "flux": "flux", "flux 2": "flux",
    "nano banana": "nano-banana", "nano-banana": "nano-banana", "nanobanana": "nano-banana",
    "seedream": "seedream",
    "qwen": "qwen-image", "qwen-image": "qwen-image", "qwen image": "qwen-image",
    "krea": "krea", "krea 2": "krea",
    "suno": "suno", "udio": "udio",
    "elevenlabs": "elevenlabs-sfx", "elevenlabs sfx": "elevenlabs-sfx", "elevenlabs-sfx": "elevenlabs-sfx",
    "elevenlabs voice": "elevenlabs-voice", "elevenlabs-voice": "elevenlabs-voice",
    "claude": "claude", "claude code": "claude", "claude opus": "claude",
    "codex": "codex",
    "gpt-6": "gpt-astra", "gpt6": "gpt-astra", "gpt-astra": "gpt-astra", "astra": "gpt-astra", "gpt-6 astra": "gpt-astra",
    "antigravity": "antigravity", "google antigravity": "antigravity",
    "gemini": "gemini", "gemini 3 pro": "gemini",
}

RESOURCE_CATEGORY_ORDER = ["ai_platforms", "tools", "assets", "creators"]
RESOURCE_CATEGORY_ALIASES = {
    "ai_platforms": "ai_platforms", "ai-platforms": "ai_platforms", "ai platforms": "ai_platforms",
    "ai_game_platforms": "ai_platforms", "platforms": "ai_platforms", "platform": "ai_platforms",
    "ai game platforms": "ai_platforms", "make": "ai_platforms",
    "tools": "tools", "tool": "tools", "toolkits": "tools", "toolkit": "tools",
    "dev_toolkits": "tools", "dev-toolkits": "tools", "dev toolkits": "tools", "hubs": "tools", "hub": "tools",
    "assets": "assets", "asset": "assets", "asset_stores": "assets", "asset-stores": "assets",
    "asset stores": "assets", "stores": "assets", "store": "assets", "packs": "assets", "pack": "assets",
    "creators": "creators", "creator": "creators", "youtube": "creators", "youtubers": "creators",
    "youtube creators": "creators", "channels": "creators", "channel": "creators",
}

# category alias lookup: lowercased alias -> ("top"|"sub", id)
CATEGORY_ALIASES: dict[str, tuple[str, str]] = {}
for _c in TOP_CATS:
    for _k in (_c["id"], _c["slug"], _c["title_en"], _c["title_ko"], _c["title_en"].replace(" & ", " "), _c["title_ko"].replace(" · ", " ")):
        CATEGORY_ALIASES[str(_k).strip().lower()] = ("top", _c["id"])
    _ds = _c.get("dataset_category")
    if _ds and DATASET_TO_TOP.get(_ds) == _c["id"]:
        CATEGORY_ALIASES[_ds.lower()] = ("top", _c["id"])
        CATEGORY_ALIASES[_ds.lower().replace("_", "-")] = ("top", _c["id"])
    for _s in _c["subcategories"]:
        for _k in (_s["id"], _s["slug"], _s["title_en"], _s["title_ko"], f'{_c["id"]}:{_s["id"]}', f'{_c["id"]}/{_s["id"]}'):
            CATEGORY_ALIASES[str(_k).strip().lower()] = ("sub", _s["id"])

TOOL_NAMES = [
    "search_ai_indie_games",
    "search_game_prompts",
    "list_prompt_categories",
    "get_build_resources",
]

_LOCK = threading.Lock()


# --------------------------------------------------------------------------- #
# Small helpers
# --------------------------------------------------------------------------- #

_WS = re.compile(r"\s+")
_TOKEN_SPLIT = re.compile(r"[\s,;/|+]+")
_PUNCT_STRIP = "\"'()[]{}<>.,!?:~`*"


def _norm(text) -> str:
    return _WS.sub(" ", str(text or "").strip().lower())


def tokenize(text) -> list[str]:
    out = []
    for tok in _TOKEN_SPLIT.split(_norm(text)):
        tok = tok.strip(_PUNCT_STRIP)
        if tok:
            out.append(tok)
    return out


def _as_int(value, default=None):
    if value is None or value == "":
        return default
    if isinstance(value, bool):
        return None
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    if isinstance(value, str) and re.fullmatch(r"\s*-?\d+\s*", value):
        return int(value.strip())
    return None


def _as_bool(value, default=False):
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        v = value.strip().lower()
        if v in ("true", "1", "yes", "y", "on"):
            return True
        if v in ("false", "0", "no", "n", "off", ""):
            return False
    if isinstance(value, (int, float)):
        return bool(value)
    return default


def _error(tool: str, code: str, message: str, field: str | None = None,
           valid_values=None, **extra) -> dict:
    err = OrderedDict([("code", code), ("message", message)])
    if field is not None:
        err["field"] = field
    if valid_values is not None:
        err["valid_values"] = list(valid_values)
    for k, v in extra.items():
        err[k] = v
    return OrderedDict([("status", "error"), ("tool", tool), ("error", err)])


def _clamp_limit(args: dict, tool: str):
    raw = args.get("limit", DEFAULT_LIMIT)
    n = _as_int(raw, None)
    if n is None:
        return None, _error(tool, "invalid_limit", "limit must be an integer between 1 and 50 (default 10).",
                            field="limit", valid_values=list(range(1, 51))[:5] + ["...", 50])
    return max(1, min(MAX_LIMIT, n)), None


def dataset_summary() -> dict:
    return OrderedDict([
        ("games", len(GAME_ITEMS)),
        ("games_with_disclosure_excerpt", sum(1 for g in GAME_ITEMS if g.get("disclosure_captured"))),
        ("resources", len(RESOURCE_ITEMS)),
        ("prompts", len(PROMPT_ITEMS)),
        ("free_sample_prompts", sum(1 for p in PROMPT_ITEMS if p.get("free_sample"))),
        ("paid_prompts", sum(1 for p in PROMPT_ITEMS if not p.get("free_sample"))),
        ("prompt_top_categories", len(TOP_CATS)),
        ("prompt_subcategories", sum(len(c["subcategories"]) for c in TOP_CATS)),
        ("platform_counts", GAMES["meta"].get("platform_counts", {})),
        ("resource_category_counts", RESOURCES["meta"].get("categories", [])),
        ("checkout_status", "coming_soon"),
        ("paid_prompt_bodies_included", False),
        ("verified_date", GAMES["meta"].get("verified_date")),
    ])


# --------------------------------------------------------------------------- #
# Tool 1 — search_ai_indie_games
# --------------------------------------------------------------------------- #

def _resolve_platform(value: str):
    key = _norm(value)
    if key in PLATFORM_ALIASES:
        return PLATFORM_ALIASES[key]
    for p in PLATFORM_ORDER:
        if key == p.lower():
            return p
    return None


def _resolve_pricing(value: str):
    key = _norm(value)
    if key in PRICING_ALIASES:
        return PRICING_ALIASES[key]
    for p in PRICING_ORDER:
        if key == p.lower():
            return p
    return None


def _game_fields(g: dict):
    return {
        "title": _norm(g.get("title")),
        "id": _norm(g.get("id")),
        "tags": [_norm(t) for t in (g.get("tags") or [])],
        "uses": [_norm(u) for u in (g.get("ai_use_types") or [])],
        "developer": _norm(g.get("developer")),
        "best": _norm(g.get("best_for_en")) + " " + _norm(g.get("best_for_ko")),
        "summary": _norm(g.get("summary_en")) + " " + _norm(g.get("summary_ko")),
    }


_GAME_SEARCH_INDEX = [(g, _game_fields(g)) for g in GAME_ITEMS]


def _score_game(g: dict, f: dict, tokens: list[str], phrase: str) -> tuple[int, int]:
    score = 0
    matched = 0
    for tok in tokens:
        hit = 0
        if tok in f["title"]:
            hit = 10
        elif tok in f["id"]:
            hit = 5
        elif any(tok in t for t in f["tags"]):
            hit = 6
        elif any(tok in u for u in f["uses"]):
            hit = 6
        elif tok in f["developer"]:
            hit = 4
        elif tok in f["best"]:
            hit = 3
        elif tok in f["summary"]:
            hit = 2
        if hit:
            matched += 1
            score += hit
    if phrase and len(tokens) > 1:
        if phrase in f["title"]:
            score += 10
        elif phrase in f["summary"]:
            score += 3
    if g.get("featured"):
        score += 1
    return matched, score


def _game_out(g: dict) -> dict:
    return OrderedDict([
        ("id", g["id"]),
        ("title", g["title"]),
        ("url", g["url"]),
        ("platform", g.get("platform")),
        ("pricing", g.get("pricing")),
        ("year", g.get("year")),
        ("developer", g.get("developer")),
        ("summary_en", g.get("summary_en")),
        ("summary_ko", g.get("summary_ko")),
        ("best_for_en", g.get("best_for_en")),
        ("best_for_ko", g.get("best_for_ko")),
        ("ai_use_types", g.get("ai_use_types") or []),
        ("ai_disclosure_excerpt", g.get("ai_disclosure_excerpt")),
        ("disclosure_captured", bool(g.get("disclosure_captured"))),
        ("tags", g.get("tags") or []),
        ("steam_appid", g.get("steam_appid")),
        ("source_type", g.get("source_type")),
        ("featured", bool(g.get("featured"))),
        ("verified_date", g.get("verified_date")),
    ])


def search_ai_indie_games(args: dict) -> dict:
    tool = "search_ai_indie_games"
    if not isinstance(args, dict):
        return _error(tool, "invalid_arguments", "arguments must be a JSON object.")
    limit, err = _clamp_limit(args, tool)
    if err:
        return err
    query = args.get("query")
    if query is None:
        return _error(tool, "missing_field", "query is required. Use \"*\" (or an empty string) to browse with filters only.", field="query")
    if not isinstance(query, str):
        return _error(tool, "invalid_type", "query must be a string.", field="query")

    platform_raw = args.get("platform")
    platform = None
    if platform_raw not in (None, "", "all", "any", "*"):
        if not isinstance(platform_raw, str):
            return _error(tool, "invalid_platform", "platform must be one of: Steam, itch.io, Mobile, Roblox, Browser, YouTube.", field="platform", valid_values=PLATFORM_ORDER)
        platform = _resolve_platform(platform_raw)
        if platform is None:
            return _error(tool, "invalid_platform", f"Unknown platform {platform_raw!r}. Use one of: Steam, itch.io, Mobile, Roblox, Browser, YouTube.", field="platform", valid_values=PLATFORM_ORDER)

    pricing_raw = args.get("pricing")
    pricing = None
    if pricing_raw not in (None, "", "all", "any", "*"):
        if not isinstance(pricing_raw, str):
            return _error(tool, "invalid_pricing", "pricing must be one of: free, freemium, paid, open_source.", field="pricing", valid_values=PRICING_ORDER)
        pricing = _resolve_pricing(pricing_raw)
        if pricing is None:
            return _error(tool, "invalid_pricing", f"Unknown pricing {pricing_raw!r}. Use one of: free, freemium, paid, open_source.", field="pricing", valid_values=PRICING_ORDER)

    year_raw = args.get("year")
    year = None
    if year_raw not in (None, "", "all", "any", "*"):
        year = _as_int(year_raw, None)
        if year is None:
            years = sorted({g.get("year") for g in GAME_ITEMS if g.get("year")})
            return _error(tool, "invalid_year", f"year must be a 4-digit integer (available: {years[0]}–{years[-1]}).", field="year", valid_values=years)

    q = "" if query.strip() in ("", "*") else query
    tokens = tokenize(q)
    phrase = _norm(q)

    candidates = []
    for g, f in _GAME_SEARCH_INDEX:
        if platform and g.get("platform") != platform:
            continue
        if pricing and g.get("pricing") != pricing:
            continue
        if year is not None and g.get("year") != year:
            continue
        candidates.append((g, f))

    loose = False
    if tokens:
        scored = []
        for g, f in candidates:
            matched, score = _score_game(g, f, tokens, phrase)
            if matched == len(tokens):
                scored.append((matched, score, g))
        if not scored:
            loose = True
            for g, f in candidates:
                matched, score = _score_game(g, f, tokens, phrase)
                if matched > 0:
                    scored.append((matched, score, g))
        scored.sort(key=lambda x: (-x[0] if loose else 0, -x[1], 0 if x[2].get("featured") else 1, _norm(x[2]["title"])))
        results = [g for _, _, g in scored[:limit]]
        total = len(scored)
    else:
        browse = sorted(candidates, key=lambda gf: (0 if gf[0].get("featured") else 1, PLATFORM_ORDER.index(gf[0]["platform"]) if gf[0].get("platform") in PLATFORM_ORDER else 99, _norm(gf[0]["title"])))
        results = [g for g, _ in browse[:limit]]
        total = len(browse)

    out = OrderedDict([
        ("status", "ok"),
        ("tool", tool),
        ("query", q or None),
        ("filters", OrderedDict([("platform", platform), ("pricing", pricing), ("year", year), ("limit", limit)])),
        ("dataset", OrderedDict([
            ("total_games", len(GAME_ITEMS)),
            ("platform_counts", GAMES["meta"].get("platform_counts", {})),
            ("pricing_counts", GAMES["meta"].get("pricing_counts", {})),
            ("verified_date", GAMES["meta"].get("verified_date")),
        ])),
        ("total_matches", total),
        ("returned", len(results)),
        ("loose_match", loose),
        ("results", [_game_out(g) for g in results]),
        ("honest_notes", [
            "258 verified AI-native or AI-disclosed indie games from the AI Game Atlas catalog (verified 2026-12-24). Every url is the live store/official link recorded in the catalog.",
            "ai_disclosure_excerpt is the store page's own AI disclosure text where captured (230 of 258 games). disclosure_captured=false means no excerpt was recorded for that entry — it does not mean the game has no AI disclosure.",
            "Ranking is deterministic keyword matching (title, tags, AI-use types, summary) — not an LLM judgement.",
            "loose_match=true means no game matched every query word, so results matching any word are shown instead.",
        ]),
    ])
    return out


# --------------------------------------------------------------------------- #
# Tool 2 — search_game_prompts
# --------------------------------------------------------------------------- #

def _resolve_category(value: str):
    key = _norm(value).strip()
    if key in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key]
    key2 = key.replace("_", "-")
    if key2 in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key2]
    key3 = key.replace("_", " ")
    if key3 in CATEGORY_ALIASES:
        return CATEGORY_ALIASES[key3]
    return None


def _resolve_model(value: str) -> str:
    key = _norm(value)
    if key in MODEL_ALIASES:
        return MODEL_ALIASES[key]
    for gid in {g for p in PROMPT_ITEMS for g in p.get("model_groups", [])}:
        if key == gid.lower() or key.replace(" ", "-") == gid.lower():
            return gid
    return key


def _matches_model(p: dict, model_key: str) -> bool:
    groups = [g.lower() for g in (p.get("model_groups") or [])]
    if model_key in groups:
        return True
    if any(model_key in g for g in groups):
        return True
    for tm in (p.get("target_models") or []):
        if model_key in _norm(tm):
            return True
    return False


def _resolve_art_style(value: str):
    key = _norm(value)
    if key in ART_STYLE_ALIASES:
        return ART_STYLE_ALIASES[key]
    key2 = key.replace("-", "_").replace(" ", "_")
    if key2 in ART_STYLE_ALIASES:
        return ART_STYLE_ALIASES[key2]
    if key2 in ART_STYLE_ORDER:
        return key2
    return None


def _prompt_fields(p: dict):
    top = TOP_BY_ID.get(p["top"], {})
    sub = SUB_BY_ID.get(p["sub"], {})
    body = (p.get("prompt_en") or "") if p.get("free_sample") else " ".join(p.get("preview_lines") or [])
    return {
        "title": _norm(p.get("title_en")) + " " + _norm(p.get("title_ko")),
        "title_en": _norm(p.get("title_en")),
        "title_ko": _norm(p.get("title_ko")),
        "id": _norm(p.get("id")),
        "tags": [_norm(t) for t in (p.get("tags") or [])],
        "models": [_norm(t) for t in (p.get("target_models") or [])],
        "groups": [_norm(t) for t in (p.get("model_groups") or [])],
        "tax": " ".join([_norm(top.get("title_en")), _norm(top.get("title_ko")), _norm(sub.get("title_en")), _norm(sub.get("title_ko")), _norm(p.get("dataset_category")), _norm(p.get("art_style"))]),
        "body": _norm(body),
    }


_PROMPT_SEARCH_INDEX = [(p, _prompt_fields(p)) for p in PROMPT_ITEMS]


def _score_prompt(p: dict, f: dict, tokens: list[str], phrase: str) -> tuple[int, int]:
    score = 0
    matched = 0
    for tok in tokens:
        hit = 0
        if tok in f["title"]:
            hit = 10
        elif tok in f["id"]:
            hit = 5
        elif any(tok in t for t in f["tags"]):
            hit = 6
        elif any(tok in t for t in f["models"]) or any(tok in t for t in f["groups"]):
            hit = 4
        elif tok in f["tax"]:
            hit = 4
        elif tok in f["body"]:
            hit = 2
        if hit:
            matched += 1
            score += hit
    if phrase and len(tokens) > 1:
        if phrase in f["title_en"] or phrase in f["title_ko"]:
            score += 10
        elif phrase in f["body"]:
            score += 2
    if p.get("free_sample"):
        score += 1
    return matched, score


def _prompt_category_block(p: dict) -> dict:
    top = TOP_BY_ID.get(p["top"], {})
    sub = SUB_BY_ID.get(p["sub"], {})
    return OrderedDict([
        ("top", p["top"]),
        ("top_title_en", top.get("title_en")),
        ("top_title_ko", top.get("title_ko")),
        ("sub", p["sub"]),
        ("sub_title_en", sub.get("title_en")),
        ("sub_title_ko", sub.get("title_ko")),
        ("dataset_category", p.get("dataset_category")),
    ])


def _prompt_out(p: dict) -> dict:
    base = OrderedDict([
        ("id", p["id"]),
        ("title_en", p.get("title_en")),
        ("title_ko", p.get("title_ko")),
        ("status", p.get("status")),
        ("free_sample", bool(p.get("free_sample"))),
        ("category", _prompt_category_block(p)),
    ])
    if p.get("free_sample"):
        base.update([
            ("prompt_en", p.get("prompt_en")),
            ("negative_rules", p.get("negative_rules") or []),
            ("variables", p.get("variables") or []),
        ])
    else:
        base.update([
            ("preview_lines", p.get("preview_lines") or []),
            ("preview_note", "2-line preview only — the full prompt body is not included in this free MCP server."),
            ("purchase_status", "coming_soon"),
            ("price", OrderedDict([
                ("currency", "USD"),
                ("single_usd", p.get("single_price_usd")),
                ("pack", (OrderedDict([
                    ("id", p.get("pack_id")),
                    ("title_en", p.get("pack_title_en")),
                    ("title_ko", p.get("pack_title_ko")),
                    ("price_usd", p.get("pack_price_usd")),
                ]) if p.get("pack_id") else None)),
                ("mega_bundle_usd", p.get("mega_bundle_usd")),
            ])),
        ])
    base.update([
        ("target_models", p.get("target_models") or []),
        ("model_groups", p.get("model_groups") or []),
        ("art_style", p.get("art_style")),
        ("media_type", p.get("media_type")),
        ("modality", p.get("modality")),
        ("aspect_ratio", p.get("aspect_ratio")),
        ("suggested_resolution", p.get("suggested_resolution")),
        ("engine_hint", p.get("engine_hint") or []),
        ("tags", p.get("tags") or []),
        ("license_note", p.get("license_note")),
        ("commercial_use", p.get("commercial_use")),
        ("source_type", p.get("source_type")),
        ("prompt_words", p.get("prompt_words")),
        ("prompt_chars", p.get("prompt_chars")),
        ("verified_date", p.get("verified_date")),
    ])
    return base


def search_game_prompts(args: dict) -> dict:
    tool = "search_game_prompts"
    if not isinstance(args, dict):
        return _error(tool, "invalid_arguments", "arguments must be a JSON object.")
    limit, err = _clamp_limit(args, tool)
    if err:
        return err
    query = args.get("query")
    if query is None:
        return _error(tool, "missing_field", "query is required. Use \"*\" (or an empty string) to browse with filters only.", field="query")
    if not isinstance(query, str):
        return _error(tool, "invalid_type", "query must be a string.", field="query")

    category_filter = None
    category_resolved = None
    category_raw = args.get("category")
    if category_raw not in (None, "", "all", "any", "*"):
        if not isinstance(category_raw, str):
            return _error(tool, "invalid_category", "category must be a top category id (vfx, characters, items, world, ui, textures-3d, code, design, audio, marketing) or a subcategory id.", field="category", valid_values=[c["id"] for c in TOP_CATS])
        category_resolved = _resolve_category(category_raw)
        if category_resolved is None:
            return _error(tool, "invalid_category", f"Unknown category {category_raw!r}. Use a top category id (vfx, characters, items, world, ui, textures-3d, code, design, audio, marketing), a subcategory id (e.g. skill-impact), or a dataset category (e.g. vfx_skill_effect).", field="category", valid_values=[c["id"] for c in TOP_CATS])

    model_key = None
    model_raw = args.get("model")
    if model_raw not in (None, "", "all", "any", "*"):
        if not isinstance(model_raw, str):
            return _error(tool, "invalid_model", "model must be a model name or id, e.g. gpt-image-2, midjourney, flux, nano-banana, claude, codex, gemini, suno, udio, elevenlabs-sfx.", field="model", valid_values=sorted({g for p in PROMPT_ITEMS for g in p.get("model_groups", [])}))
        model_key = _resolve_model(model_raw)

    art_style = None
    art_raw = args.get("art_style")
    if art_raw not in (None, "", "all", "any", "*"):
        if not isinstance(art_raw, str):
            return _error(tool, "invalid_art_style", "art_style must be one of the taxonomy art styles.", field="art_style", valid_values=ART_STYLE_ORDER)
        art_style = _resolve_art_style(art_raw)
        if art_style is None:
            return _error(tool, "invalid_art_style", f"Unknown art_style {art_raw!r}. Use one of: {', '.join(ART_STYLE_ORDER)}.", field="art_style", valid_values=ART_STYLE_ORDER)

    free_only = _as_bool(args.get("free_only"), False)

    q = "" if query.strip() in ("", "*") else query
    tokens = tokenize(q)
    phrase = _norm(q)

    candidates = []
    for p, f in _PROMPT_SEARCH_INDEX:
        if free_only and not p.get("free_sample"):
            continue
        if category_resolved:
            kind, cid = category_resolved
            if kind == "top" and cid not in p.get("top_ids", []):
                continue
            if kind == "sub" and cid not in p.get("subs", []):
                continue
        if model_key and not _matches_model(p, model_key):
            continue
        if art_style and _norm(p.get("art_style")) != art_style:
            continue
        candidates.append((p, f))

    loose = False
    if tokens:
        scored = []
        for p, f in candidates:
            matched, score = _score_prompt(p, f, tokens, phrase)
            if matched == len(tokens):
                scored.append((matched, score, p))
        if not scored:
            loose = True
            for p, f in candidates:
                matched, score = _score_prompt(p, f, tokens, phrase)
                if matched > 0:
                    scored.append((matched, score, p))
        scored.sort(key=lambda x: (-x[0] if loose else 0, -x[1], 0 if x[2].get("free_sample") else 1, _norm(x[2]["id"])))
        results = [p for _, _, p in scored[:limit]]
        total = len(scored)
    else:
        browse = sorted(candidates, key=lambda pf: (0 if pf[0].get("free_sample") else 1, _norm(pf[0]["id"])))
        results = [p for p, _ in browse[:limit]]
        total = len(browse)

    return OrderedDict([
        ("status", "ok"),
        ("tool", tool),
        ("query", q or None),
        ("filters", OrderedDict([
            ("category", (OrderedDict([("kind", category_resolved[0]), ("id", category_resolved[1])]) if category_resolved else None)),
            ("model", model_key),
            ("art_style", art_style),
            ("free_only", free_only),
            ("limit", limit),
        ])),
        ("dataset", OrderedDict([
            ("total_prompts", len(PROMPT_ITEMS)),
            ("free_samples", sum(1 for p in PROMPT_ITEMS if p.get("free_sample"))),
            ("paid_prompts", sum(1 for p in PROMPT_ITEMS if not p.get("free_sample"))),
            ("checkout_status", "coming_soon"),
            ("paid_prompt_bodies_included", False),
            ("verified_date", PROMPTS["meta"].get("verified_date")),
        ])),
        ("total_matches", total),
        ("returned", len(results)),
        ("loose_match", loose),
        ("results", [_prompt_out(p) for p in results]),
        ("honest_notes", [
            "Free-sample prompts (free_sample=true) return the full English prompt, negative rules and variables — 100% original templates from AI Game Atlas.",
            "Paid prompts return a 2-line preview and the listed price only. Checkout is Coming soon — there is no purchase link in this response.",
            "105 prompts are original templates (no paid third-party prompt bodies were copied); paid prompt bodies are not included in this free MCP server.",
            "loose_match=true means no prompt matched every query word, so results matching any word are shown instead.",
        ]),
    ])


# --------------------------------------------------------------------------- #
# Tool 3 — list_prompt_categories
# --------------------------------------------------------------------------- #

def list_prompt_categories(args: dict) -> dict:
    tool = "list_prompt_categories"
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return _error(tool, "invalid_arguments", "arguments must be a JSON object.")
    top_raw = args.get("top_category")
    selected = None
    matched_sub = None
    if top_raw not in (None, "", "all", "any", "*"):
        if not isinstance(top_raw, str):
            return _error(tool, "invalid_top_category", "top_category must be a top category id, slug or title (e.g. vfx, characters, items, world, ui, textures-3d, code, design, audio, marketing).", field="top_category", valid_values=[c["id"] for c in TOP_CATS])
        resolved = _resolve_category(top_raw)
        if resolved is None:
            return _error(tool, "invalid_top_category", f"Unknown top_category {top_raw!r}. Use one of: {', '.join(c['id'] for c in TOP_CATS)}.", field="top_category", valid_values=[c["id"] for c in TOP_CATS])
        kind, cid = resolved
        if kind == "top":
            selected = cid
        else:
            selected = SUB_PARENT.get(cid)
            matched_sub = cid

    cross_tagged = sum(1 for p in PROMPT_ITEMS if len(p.get("top_ids") or []) > 1)

    cats = []
    for c in TOP_CATS:
        if selected and c["id"] != selected:
            continue
        subs = []
        for s in c["subcategories"]:
            subs.append(OrderedDict([
                ("id", s["id"]),
                ("slug", s.get("slug")),
                ("title_en", s.get("title_en")),
                ("title_ko", s.get("title_ko")),
                ("description_ko", s.get("description_ko")),
                ("search_keywords", s.get("search_keywords") or []),
                ("prompt_count", s.get("prompt_count")),
                ("free_sample_count", s.get("free_sample_count")),
                ("free_sample_ids", s.get("free_sample_ids") or []),
                ("seed_prompt_ids_count", s.get("seed_count")),
            ]))
        entry = OrderedDict([
            ("id", c["id"]),
            ("slug", c.get("slug")),
            ("title_en", c.get("title_en")),
            ("title_ko", c.get("title_ko")),
            ("tagline_ko", c.get("tagline_ko")),
            ("description_ko", c.get("description_ko")),
            ("icon", c.get("icon")),
            ("color", c.get("color")),
            ("dataset_category", c.get("dataset_category")),
            ("prompt_count", c.get("prompt_count")),
            ("free_sample_count", c.get("free_sample_count")),
            ("subcategories", subs),
        ])
        if matched_sub:
            entry["matched_subcategory"] = matched_sub
        cats.append(entry)

    return OrderedDict([
        ("status", "ok"),
        ("tool", tool),
        ("top_category", selected),
        ("matched_subcategory", matched_sub),
        ("total_top_categories", len(TOP_CATS)),
        ("total_subcategories", sum(len(c["subcategories"]) for c in TOP_CATS)),
        ("total_prompts", len(PROMPT_ITEMS)),
        ("free_samples", sum(1 for p in PROMPT_ITEMS if p.get("free_sample"))),
        ("returned_top_categories", len(cats)),
        ("cross_tagged_prompts", cross_tagged),
        ("checkout_status", "coming_soon"),
        ("top_categories", cats),
        ("honest_notes", [
            "10 top categories x 6 subcategories = 60 categories (prompt taxonomy v1.0, 2026-12-24).",
            "prompt_count counts taxonomy-tagged prompts; 4 prompts are cross-tagged in two top categories, so top-category counts add up to slightly more than 105.",
            "free_sample_count / free_sample_ids show which prompts have a full free prompt body available via search_game_prompts.",
            "Paid prompts are Coming soon — this server has no checkout or purchase link.",
        ]),
    ])


# --------------------------------------------------------------------------- #
# Tool 4 — get_build_resources
# --------------------------------------------------------------------------- #

def _resolve_resource_category(value: str):
    key = _norm(value)
    if key in RESOURCE_CATEGORY_ALIASES:
        return RESOURCE_CATEGORY_ALIASES[key]
    key2 = key.replace("-", "_").replace(" ", "_")
    if key2 in RESOURCE_CATEGORY_ALIASES:
        return RESOURCE_CATEGORY_ALIASES[key2]
    return None


def _resource_fields(r: dict):
    return {
        "title": _norm(r.get("title")),
        "id": _norm(r.get("id")),
        "tags": [_norm(t) for t in (r.get("tags") or [])],
        "best": _norm(r.get("best_for_en")) + " " + _norm(r.get("best_for_ko")),
        "summary": _norm(r.get("summary_en")) + " " + _norm(r.get("summary_ko")),
        "cat": _norm(r.get("category_name_en")) + " " + _norm(r.get("category_name_ko")),
    }


_RESOURCE_SEARCH_INDEX = [(r, _resource_fields(r)) for r in RESOURCE_ITEMS]


def _score_resource(r: dict, f: dict, tokens: list[str], phrase: str) -> tuple[int, int]:
    score = 0
    matched = 0
    for tok in tokens:
        hit = 0
        if tok in f["title"]:
            hit = 10
        elif tok in f["id"]:
            hit = 5
        elif any(tok in t for t in f["tags"]):
            hit = 6
        elif tok in f["cat"]:
            hit = 4
        elif tok in f["best"]:
            hit = 3
        elif tok in f["summary"]:
            hit = 2
        if hit:
            matched += 1
            score += hit
    if phrase and len(tokens) > 1:
        if phrase in f["title"]:
            score += 10
        elif phrase in f["summary"]:
            score += 3
    if r.get("featured"):
        score += 1
    return matched, score


def _resource_out(r: dict) -> dict:
    return OrderedDict([
        ("id", r["id"]),
        ("title", r["title"]),
        ("url", r["url"]),
        ("category", r["category"]),
        ("category_name_en", r.get("category_name_en")),
        ("category_name_ko", r.get("category_name_ko")),
        ("summary_en", r.get("summary_en")),
        ("summary_ko", r.get("summary_ko")),
        ("best_for_en", r.get("best_for_en")),
        ("best_for_ko", r.get("best_for_ko")),
        ("pricing", r.get("pricing")),
        ("tags", r.get("tags") or []),
        ("source_type", r.get("source_type")),
        ("featured", bool(r.get("featured"))),
        ("verified_date", r.get("verified_date")),
    ])


def get_build_resources(args: dict) -> dict:
    tool = "get_build_resources"
    if args is None:
        args = {}
    if not isinstance(args, dict):
        return _error(tool, "invalid_arguments", "arguments must be a JSON object.")
    limit, err = _clamp_limit(args, tool)
    if err:
        return err

    category_filter = None
    category_raw = args.get("category")
    if category_raw not in (None, "", "all", "any", "*"):
        if not isinstance(category_raw, str):
            return _error(tool, "invalid_category", "category must be one of: ai_platforms, tools, assets, creators.", field="category", valid_values=RESOURCE_CATEGORY_ORDER)
        category_filter = _resolve_resource_category(category_raw)
        if category_filter is None:
            return _error(tool, "invalid_category", f"Unknown category {category_raw!r}. Use one of: ai_platforms, tools, assets, creators.", field="category", valid_values=RESOURCE_CATEGORY_ORDER)

    query = args.get("query")
    if query is not None and not isinstance(query, str):
        return _error(tool, "invalid_type", "query must be a string.", field="query")
    q = "" if not query or query.strip() in ("", "*") else query
    tokens = tokenize(q)
    phrase = _norm(q)

    candidates = []
    for r, f in _RESOURCE_SEARCH_INDEX:
        if category_filter and r.get("category") != category_filter:
            continue
        candidates.append((r, f))

    loose = False
    if tokens:
        scored = []
        for r, f in candidates:
            matched, score = _score_resource(r, f, tokens, phrase)
            if matched == len(tokens):
                scored.append((matched, score, r))
        if not scored:
            loose = True
            for r, f in candidates:
                matched, score = _score_resource(r, f, tokens, phrase)
                if matched > 0:
                    scored.append((matched, score, r))
        scored.sort(key=lambda x: (-x[0] if loose else 0, -x[1], 0 if x[2].get("featured") else 1, _norm(x[2]["title"])))
        results = [r for _, _, r in scored[:limit]]
        total = len(scored)
    else:
        browse = sorted(candidates, key=lambda rf: (
            0 if rf[0].get("featured") else 1,
            RESOURCE_CATEGORY_ORDER.index(rf[0]["category"]) if rf[0].get("category") in RESOURCE_CATEGORY_ORDER else 99,
            _norm(rf[0]["title"]),
        ))
        results = [r for r, _ in browse[:limit]]
        total = len(browse)

    return OrderedDict([
        ("status", "ok"),
        ("tool", tool),
        ("query", q or None),
        ("filters", OrderedDict([("category", category_filter), ("limit", limit)])),
        ("dataset", OrderedDict([
            ("total_resources", len(RESOURCE_ITEMS)),
            ("category_counts", {c["id"]: c["count"] for c in RESOURCES["meta"].get("categories", [])}),
            ("verified_date", RESOURCES["meta"].get("verified_date")),
        ])),
        ("total_matches", total),
        ("returned", len(results)),
        ("loose_match", loose),
        ("results", [_resource_out(r) for r in results]),
        ("honest_notes", [
            "Build Your Own shelf: 64 resources across ai_platforms (14), tools (16), assets (18) and creators (16) from the AI Game Atlas catalog.",
            "Every url is the live link recorded in the catalog (verified 2026-12-24).",
            "Ranking is deterministic keyword matching — not an LLM judgement.",
        ]),
    ])


# --------------------------------------------------------------------------- #
# Dispatcher
# --------------------------------------------------------------------------- #

_DISPATCH = {
    "search_ai_indie_games": search_ai_indie_games,
    "search_game_prompts": search_game_prompts,
    "list_prompt_categories": list_prompt_categories,
    "get_build_resources": get_build_resources,
}


def call_tool(name: str, args: dict | None) -> dict:
    """Run one tool deterministically. Unknown tools return an error payload."""
    if name not in _DISPATCH:
        return _error(name or "unknown", "unknown_tool", f"Unknown tool {name!r}. Available tools: {', '.join(TOOL_NAMES)}.", valid_values=TOOL_NAMES)
    if args is None:
        args = {}
    try:
        return _DISPATCH[name](args)
    except Exception as e:  # noqa: BLE001 — defend the server loop
        return _error(name, "internal_error", f"{type(e).__name__}: {e}")
