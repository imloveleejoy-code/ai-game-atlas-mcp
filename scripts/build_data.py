#!/usr/bin/env python3
"""Build the AI Game Atlas MCP data snapshot.

READ-ONLY on the source folders — this script never writes outside
projects/ai-game-atlas-mcp/data/.

Sources (read-only):
  · projects/ai-game-atlas/data/catalog.json
      -> 258 AI indie games (category == ai_games) + 64 Build Your Own resources
  · projects/ai-game-atlas-research/prompts/game_prompt_examples_v2.json
      -> 105 original game prompts (falls back to game_prompt_examples.json)
  · projects/ai-game-atlas-research/prompts/taxonomy.json
      -> 10 top x 6 sub = 60 prompt categories

Honest-data rules baked in:
  · Paid prompt bodies are NEVER copied into the snapshot. Only a 2-line preview,
    the listed price and a "Coming soon" status are shipped for the 95 paid items.
  · The 10 free_sample prompts keep the full English prompt, negative rules and variables.
  · ai_disclosure_excerpt is the source's own AI disclosure text (230 of 258 games have it);
    the other 28 are marked disclosure_captured=false — nothing is invented.

Run: python3 scripts/build_data.py
"""
from __future__ import annotations

import json
import re
from collections import Counter, OrderedDict
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROJECT = HERE.parent
WORKSPACE = PROJECT.parents[1]
CATALOG = WORKSPACE / "projects" / "ai-game-atlas" / "data" / "catalog.json"
PROMPTS_DIR = WORKSPACE / "projects" / "ai-game-atlas-research" / "prompts"
PROMPTS_V2 = PROMPTS_DIR / "game_prompt_examples_v2.json"
PROMPTS_V1 = PROMPTS_DIR / "game_prompt_examples.json"
TAXONOMY = PROMPTS_DIR / "taxonomy.json"
OUT_DIR = PROJECT / "data"

# dataset category (game_prompt_examples) -> primary top category id (taxonomy)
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

MODALITY_BY_DATASET = {
    "audio_bgm_sfx": "audio",
    "game_code_shader": "code",
    "design_narrative": "text",
}

# target_models label -> taxonomy target_model group id
MODEL_GROUPS = [
    ("gpt-image-2", ["GPT Image 2"]),
    ("midjourney", ["Midjourney v7"]),
    ("flux", ["Flux 2"]),
    ("nano-banana", ["Nano Banana Pro", "Nano Banana 2"]),
    ("seedream", ["Seedream 5.0"]),
    ("qwen-image", ["Qwen Image 3"]),
    ("krea", ["Krea 2"]),
    ("suno", ["Suno v5", "Suno SFX"]),
    ("udio", ["Udio"]),
    ("elevenlabs-sfx", ["ElevenLabs SFX"]),
    ("elevenlabs-voice", ["ElevenLabs Voice", "ElevenLabs TTS"]),
    ("claude", ["Claude Opus 5.5", "Claude Code"]),
    ("codex", ["Codex"]),
    ("gpt-astra", ["GPT-6", "GPT-6 Astra"]),
    ("antigravity", ["Google Antigravity"]),
    ("gemini", ["Gemini 3 Pro"]),
]

PACK_EN = {
    "pack_vfx_starter": "VFX Starter Pack (12 prompts)",
    "pack_world_tiles": "World Tileset & Background Pack (14 prompts)",
    "pack_char_sheets": "Character Sheet Pipeline Pack (17 prompts)",
    "pack_item_icons": "Item Icon Pack (10 prompts)",
    "pack_ui_kit": "Game UI & HUD Kit Pack (10 prompts)",
    "pack_code_shaders": "Game Code, Shaders & Engine Pack (12 prompts)",
    "pack_design_narrative": "Design & Narrative Pack (10 prompts)",
    "pack_audio": "Sound, BGM & SFX Pack (10 prompts)",
    "pack_store_art": "Store & Marketing Art Pack (10 prompts)",
    "mega_bundle": "Mega Bundle — all 105 game prompts",
}

RESOURCE_CATEGORY_NAMES = {
    "ai_platforms": {"en": "AI Game Platforms", "ko": "AI 게임 플랫폼"},
    "tools": {"en": "Dev Toolkits & Hubs", "ko": "개발 툴킷 & 허브"},
    "assets": {"en": "Asset Stores & Packs", "ko": "에셋 스토어 & 팩"},
    "creators": {"en": "YouTube Creators", "ko": "유튜브 크리에이터"},
}


def load_json(p: Path):
    with p.open(encoding="utf-8") as f:
        return json.load(f)


def write_json(name: str, obj) -> Path:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    p = OUT_DIR / name
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    return p


def model_groups_of(target_models):
    out = []
    for t in target_models or []:
        tl = str(t).strip().lower()
        for gid, labels in MODEL_GROUPS:
            if tl in [x.lower() for x in labels]:
                if gid not in out:
                    out.append(gid)
    return out


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def make_preview_lines(text: str, limit: int = 240):
    """Return a honest 2-line preview (about 240 chars total) of a paid prompt."""
    t = normalize_space(text)
    if len(t) <= limit:
        chunk = t
    else:
        cut = t[:limit]
        sp = cut.rfind(" ")
        if sp > limit * 0.6:
            cut = cut[:sp]
        chunk = cut.rstrip(" ,.;:-") + "…"
    if len(chunk) <= 60:
        return [chunk]
    # split near the middle at a sentence or word boundary
    mid = len(chunk) // 2
    sentence_break = -1
    for m in re.finditer(r"[.;:]\s", chunk):
        if 40 <= m.end() <= len(chunk) - 30 and abs(m.end() - mid) < abs((sentence_break if sentence_break > 0 else mid) - mid):
            sentence_break = m.end()
    if sentence_break > 0:
        cut = sentence_break
    else:
        sp = chunk.rfind(" ", max(30, mid - 30), min(len(chunk) - 1, mid + 30))
        cut = sp + 1 if sp > 0 else mid
    line1 = chunk[:cut].strip()
    line2 = chunk[cut:].strip()
    if not line1:
        line1, line2 = chunk, ""
    return [line1] if not line2 else [line1, line2]


def build_games_resources(catalog: dict):
    items = catalog["items"]
    games, resources = [], []
    for it in items:
        cat = it.get("category")
        if cat == "ai_games":
            excerpt = it.get("ai_disclosure_excerpt")
            games.append(OrderedDict([
                ("id", it["id"]),
                ("title", it["title"]),
                ("url", it["url"]),
                ("platform", it.get("platform")),
                ("pricing", it.get("pricing")),
                ("year", it.get("year")),
                ("developer", it.get("developer")),
                ("summary_en", it.get("summary_en")),
                ("summary_ko", it.get("summary_ko")),
                ("best_for_en", it.get("best_for_en")),
                ("best_for_ko", it.get("best_for_ko")),
                ("tags", it.get("tags", [])),
                ("ai_use_types", it.get("ai_use_types") or []),
                ("ai_disclosure_excerpt", excerpt),
                ("disclosure_captured", bool(excerpt)),
                ("steam_appid", it.get("steam_appid")),
                ("source_type", it.get("source_type", "game")),
                ("featured", bool(it.get("featured"))),
                ("verified_date", it.get("verified_date")),
            ]))
        elif cat in RESOURCE_CATEGORY_NAMES:
            resources.append(OrderedDict([
                ("id", it["id"]),
                ("title", it["title"]),
                ("url", it["url"]),
                ("category", cat),
                ("category_name_en", RESOURCE_CATEGORY_NAMES[cat]["en"]),
                ("category_name_ko", RESOURCE_CATEGORY_NAMES[cat]["ko"]),
                ("summary_en", it.get("summary_en")),
                ("summary_ko", it.get("summary_ko")),
                ("best_for_en", it.get("best_for_en")),
                ("best_for_ko", it.get("best_for_ko")),
                ("pricing", it.get("pricing")),
                ("tags", it.get("tags", [])),
                ("source_type", it.get("source_type")),
                ("featured", bool(it.get("featured"))),
                ("verified_date", it.get("verified_date")),
            ]))
        else:
            raise SystemExit(f"unknown catalog category: {cat!r} ({it.get('id')})")

    meta = catalog.get("meta", {})
    gmeta = OrderedDict([
        ("source", "projects/ai-game-atlas/data/catalog.json"),
        ("brand", meta.get("brand", "AI Game Atlas")),
        ("verified_date", meta.get("verified_date")),
        ("total", len(games)),
        ("platform_counts", dict(Counter(g["platform"] for g in games))),
        ("pricing_counts", dict(Counter(g["pricing"] for g in games))),
        ("year_counts", {str(k): v for k, v in sorted(Counter(g["year"] for g in games).items(), key=lambda x: (x[0] is None, x[0]))}),
        ("disclosure_captured", sum(1 for g in games if g["disclosure_captured"])),
        ("disclosure_not_captured", sum(1 for g in games if not g["disclosure_captured"])),
        ("platform_order", meta.get("platform_order", [])),
        ("pricing_labels", meta.get("pricing_labels", {})),
        ("note", "258 verified AI-native or AI-disclosed indie games across Steam, itch.io, Mobile, Roblox, Browser and YouTube. ai_disclosure_excerpt is the source's own disclosure text where captured."),
    ])
    rmeta = OrderedDict([
        ("source", "projects/ai-game-atlas/data/catalog.json"),
        ("brand", meta.get("brand", "AI Game Atlas")),
        ("verified_date", meta.get("verified_date")),
        ("total", len(resources)),
        ("categories", [
            OrderedDict([("id", k), ("name_en", v["en"]), ("name_ko", v["ko"]),
                         ("count", sum(1 for r in resources if r["category"] == k))])
            for k, v in RESOURCE_CATEGORY_NAMES.items()
        ]),
        ("note", "Build Your Own shelf: AI game platforms, dev toolkits & hubs, asset stores & packs, and YouTube creators."),
    ])
    return {"meta": gmeta, "items": games}, {"meta": rmeta, "items": resources}


def build_prompts(v2: dict, taxonomy: dict):
    raw_items = v2["items"]
    tops = taxonomy["top_categories"]
    sub_lookup = {t["id"]: t.get("subcategories", []) for t in tops}

    # seed_prompt_ids -> (top, sub) hits in taxonomy order
    hits: dict[str, list[tuple[str, str]]] = {}
    for t in tops:
        for s in t.get("subcategories", []):
            for pid in s.get("seed_prompt_ids", []):
                hits.setdefault(pid, [])
                pair = (t["id"], s["id"])
                if pair not in hits[pid]:
                    hits[pid].append(pair)

    def pick_fallback_sub(it, top):
        hay = " ".join([
            it.get("title_en", ""), it.get("title_ko", ""),
            " ".join(it.get("tags", [])), (it.get("prompt_en") or "")[:600],
        ]).lower()
        best, best_score = None, -1.0
        for sub in sub_lookup[top]:
            kws = [str(k).lower() for k in sub.get("search_keywords", [])]
            score = sum(1 for k in kws if k and k in hay)
            if score > best_score:
                best, best_score = sub["id"], score
        return best or sub_lookup[top][0]["id"]

    pack_meta = (v2.get("meta", {}).get("packs") or {})
    items_out = []
    fallback_ids = []
    for it in raw_items:
        pid = it["id"]
        h = hits.get(pid, [])
        if h:
            tids, subs = [], []
            for tp, _ in h:
                if tp not in tids:
                    tids.append(tp)
            for _, sb in h:
                if sb not in subs:
                    subs.append(sb)
            primary_top = tids[0]
        else:
            primary_top = DATASET_TO_TOP.get(it.get("category", ""), tops[0]["id"])
            tids = [primary_top]
            subs = [pick_fallback_sub(it, primary_top)]
            fallback_ids.append(OrderedDict([("id", pid), ("top", primary_top), ("sub", subs[0])]))
        primary_sub = subs[0]
        dataset_cat = it.get("category")
        modality = MODALITY_BY_DATASET.get(dataset_cat, "image")
        free = bool(it.get("free_sample"))
        full_prompt = (it.get("prompt_en") or "").strip()
        pack_id = it.get("pack_id")
        pack_price = it.get("pack_price_usd")
        if pack_id and pack_id in pack_meta and pack_price is None:
            pack_price = pack_meta[pack_id].get("price_usd")

        common = OrderedDict([
            ("id", pid),
            ("title_en", it.get("title_en") or pid),
            ("title_ko", it.get("title_ko") or it.get("title_en") or pid),
            ("dataset_category", dataset_cat),
            ("top", primary_top),
            ("top_ids", tids),
            ("sub", primary_sub),
            ("subs", subs),
            ("sub_fallback", not bool(h)),
            ("media_type", it.get("media_type") or ("image" if modality == "image" else "text_demo")),
            ("modality", modality),
            ("art_style", it.get("art_style") or "n/a"),
            ("target_models", it.get("target_models", [])),
            ("model_groups", model_groups_of(it.get("target_models"))),
            ("engine_hint", it.get("engine_hint", [])),
            ("aspect_ratio", it.get("aspect_ratio") or "n/a"),
            ("suggested_resolution", it.get("suggested_resolution") or "n/a"),
            ("tags", it.get("tags", [])),
            ("free_sample", free),
            ("source_type", it.get("source_type", "original_template")),
            ("commercial_use", it.get("commercial_use")),
            ("license_note", it.get("license_note")),
            ("verified_date", it.get("verified_date")),
        ])

        if free:
            common["status"] = "free_sample"
            common["prompt_en"] = full_prompt
            common["negative_rules"] = it.get("negative_rules", [])
            common["variables"] = it.get("variables_to_fill") or list((it.get("variables") or {}).keys())
            common["prompt_words"] = len(full_prompt.split())
            common["prompt_chars"] = len(full_prompt)
        else:
            common["status"] = "Coming soon"
            common["purchase_status"] = "coming_soon"
            common["preview_lines"] = make_preview_lines(full_prompt)
            common["prompt_words"] = len(full_prompt.split())
            common["prompt_chars"] = len(full_prompt)
            common["single_price_usd"] = it.get("single_price_usd")
            common["pack_id"] = pack_id
            common["pack_title_ko"] = it.get("pack_title_ko") or (pack_meta.get(pack_id, {}) or {}).get("title_ko")
            common["pack_title_en"] = PACK_EN.get(pack_id) if pack_id else None
            common["pack_price_usd"] = pack_price
            common["mega_bundle_usd"] = it.get("mega_bundle_price_usd")
            common["note"] = "Preview only — the full prompt body is not included in this free MCP server. Checkout is Coming soon; there is no purchase link."
        items_out.append(common)

    # counts per sub / top
    sub_counts = Counter(s for it in items_out for s in it["subs"])
    top_counts = Counter(t for it in items_out for t in it["top_ids"])
    sub_free = Counter(s for it in items_out if it["free_sample"] for s in it["subs"])
    top_free = Counter(t for it in items_out if it["free_sample"] for t in it["top_ids"])

    cats_out = []
    for t in tops:
        tid = t["id"]
        subs_out = []
        for s in t.get("subcategories", []):
            sid = s["id"]
            seed_ids = s.get("seed_prompt_ids", [])
            subs_out.append(OrderedDict([
                ("id", sid),
                ("slug", s.get("slug", sid)),
                ("title_en", s.get("title_en") or sid),
                ("title_ko", s.get("title_ko") or s.get("title_en") or sid),
                ("description_ko", s.get("description_ko", "")),
                ("search_keywords", s.get("search_keywords", [])),
                ("seed_prompt_ids", seed_ids),
                ("seed_count", s.get("seed_count", len(seed_ids))),
                ("prompt_count", sub_counts.get(sid, 0)),
                ("free_sample_count", sub_free.get(sid, 0)),
                ("free_sample_ids", [it["id"] for it in items_out if it["free_sample"] and sid in it["subs"]]),
            ]))
        cats_out.append(OrderedDict([
            ("id", tid),
            ("slug", t.get("slug", tid)),
            ("title_en", t.get("title_en") or tid),
            ("title_ko", t.get("title_ko") or t.get("title_en") or tid),
            ("tagline_ko", t.get("tagline_ko", "")),
            ("description_ko", t.get("description_ko", "")),
            ("icon", t.get("icon", "square")),
            ("color", t.get("color", "#2563EB")),
            ("dataset_category", t.get("dataset_category")),
            ("prompt_count", top_counts.get(tid, 0)),
            ("free_sample_count", top_free.get(tid, 0)),
            ("subcategories", subs_out),
        ]))

    prices = sorted({it["single_price_usd"] for it in items_out if not it["free_sample"] and it.get("single_price_usd")})
    packs = sorted({it["pack_price_usd"] for it in items_out if not it["free_sample"] and it.get("pack_price_usd")})
    mega = sorted({it["mega_bundle_usd"] for it in items_out if not it["free_sample"] and it.get("mega_bundle_usd")})
    src_meta = v2.get("meta", {})
    pmeta = OrderedDict([
        ("title", "AI Game Atlas — Game Prompt Library (105 original prompts)"),
        ("version", src_meta.get("version", "2.0")),
        ("verified_date", src_meta.get("verified_date")),
        ("total", len(items_out)),
        ("free_samples", sum(1 for it in items_out if it["free_sample"])),
        ("paid_samples", sum(1 for it in items_out if not it["free_sample"])),
        ("single_price_range_usd", [prices[0], prices[-1]] if prices else []),
        ("pack_price_range_usd", [packs[0], packs[-1]] if packs else []),
        ("mega_bundle_usd", mega[0] if mega else None),
        ("currency", "USD"),
        ("checkout_status", "coming_soon"),
        ("paid_prompt_bodies_included", False),
        ("source_type_counts", src_meta.get("source_type_counts", {})),
        ("media_type_counts", src_meta.get("media_type_counts", {})),
        ("fallback_ids", fallback_ids),
        ("legal_rules", src_meta.get("legal_rules", [])),
        ("note", "105 original, commercial-safe game-development prompt templates. 10 free samples ship the full prompt; 95 paid prompts ship a 2-line preview + listed price only (checkout Coming soon, no purchase link)."),
    ])
    return {"meta": pmeta, "categories": cats_out, "items": items_out}


def build_taxonomy(taxonomy: dict, prompts_doc: dict):
    tmeta = taxonomy.get("meta", {})
    cats = prompts_doc["categories"]
    out = OrderedDict([
        ("meta", OrderedDict([
            ("title", tmeta.get("title", "Prompt category menu (IA)")),
            ("version", tmeta.get("version", "1.0")),
            ("date", tmeta.get("date")),
            ("top_category_count", len(cats)),
            ("subcategory_count", sum(len(c["subcategories"]) for c in cats)),
            ("total_prompts", prompts_doc["meta"]["total"]),
            ("free_samples", prompts_doc["meta"]["free_samples"]),
            ("view_order", [c["id"] for c in cats]),
        ])),
        ("top_categories", cats),
    ])
    return out


def main() -> int:
    catalog = load_json(CATALOG)
    prompts_path = PROMPTS_V2 if PROMPTS_V2.is_file() else PROMPTS_V1
    if not prompts_path.is_file():
        raise SystemExit("game prompt dataset not found")
    v2 = load_json(prompts_path)
    taxonomy = load_json(TAXONOMY)

    games_doc, resources_doc = build_games_resources(catalog)
    prompts_doc = build_prompts(v2, taxonomy)
    taxonomy_doc = build_taxonomy(taxonomy, prompts_doc)

    meta_doc = OrderedDict([
        ("brand", "AI Game Atlas"),
        ("service", "ai-game-atlas"),
        ("built_at", datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")),
        ("sources", [
            "projects/ai-game-atlas/data/catalog.json",
            str(prompts_path.relative_to(WORKSPACE)),
            "projects/ai-game-atlas-research/prompts/taxonomy.json",
        ]),
        ("counts", OrderedDict([
            ("games", len(games_doc["items"])),
            ("resources", len(resources_doc["items"])),
            ("prompts", len(prompts_doc["items"])),
            ("prompts_free_samples", prompts_doc["meta"]["free_samples"]),
            ("prompt_top_categories", len(taxonomy_doc["top_categories"])),
            ("prompt_subcategories", sum(len(c["subcategories"]) for c in taxonomy_doc["top_categories"])),
        ])),
        ("verified_date", catalog.get("meta", {}).get("verified_date")),
        ("checkout_status", "coming_soon"),
        ("paid_prompt_bodies_included", False),
    ])

    paths = [
        write_json("games.json", games_doc),
        write_json("resources.json", resources_doc),
        write_json("prompts.json", prompts_doc),
        write_json("taxonomy.json", taxonomy_doc),
        write_json("meta.json", meta_doc),
    ]
    for p in paths:
        print(f"wrote {p.relative_to(PROJECT)}  {p.stat().st_size:,} B")
    print("counts:", json.dumps(meta_doc["counts"], ensure_ascii=False))
    # honesty checks
    leaked = [it["id"] for it in prompts_doc["items"] if not it["free_sample"] and it.get("prompt_en")]
    if leaked:
        raise SystemExit(f"paid prompt bodies leaked: {leaked}")
    assert all(it.get("prompt_en") and it.get("negative_rules") for it in prompts_doc["items"] if it["free_sample"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
