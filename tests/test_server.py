#!/usr/bin/env python3
"""AI Game Atlas MCP — unit + HTTP tests (stdlib unittest only).

Run:  python3 -m unittest projects/ai-game-atlas-mcp/tests/test_server.py -v
"""
from __future__ import annotations

import json
import sys
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

PROJECT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT))

import atlas  # noqa: E402
import server  # noqa: E402


def _req(url, method="GET", payload=None, headers=None, raw_body=None):
    data = None
    hdrs = {"Accept": "application/json, text/event-stream"}
    if headers:
        hdrs.update(headers)
    if raw_body is not None:
        data = raw_body if isinstance(raw_body, bytes) else raw_body.encode("utf-8")
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            body = resp.read()
            return resp.status, dict(resp.headers), body
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, dict(e.headers), body


def _json(body):
    return json.loads(body.decode("utf-8")) if body else None


def _start_server(free_calls=1000, rate_max=100000, rate_enabled=False, window=60.0):
    cfg = server.Config()
    cfg.free_calls_per_day = free_calls
    cfg.rate_limit_enabled = rate_enabled
    cfg.rate_limit_max_calls = rate_max
    cfg.rate_limit_window_seconds = window
    cfg.public_base_url = ""
    httpd = server.AtlasHTTPServer(cfg, host="127.0.0.1", port=0)
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    return httpd, base


class DataTests(unittest.TestCase):
    def test_counts(self):
        ds = atlas.dataset_summary()
        self.assertEqual(ds["games"], 258)
        self.assertEqual(ds["resources"], 64)
        self.assertEqual(ds["prompts"], 105)
        self.assertEqual(ds["free_sample_prompts"], 10)
        self.assertEqual(ds["paid_prompts"], 95)
        self.assertEqual(ds["prompt_top_categories"], 10)
        self.assertEqual(ds["prompt_subcategories"], 60)
        self.assertEqual(ds["games_with_disclosure_excerpt"], 230)
        self.assertEqual(ds["checkout_status"], "coming_soon")
        self.assertFalse(ds["paid_prompt_bodies_included"])
        self.assertEqual(ds["verified_date"], "2026-12-24")

    def test_platform_counts(self):
        pc = atlas.GAMES["meta"]["platform_counts"]
        self.assertEqual(pc, {"Steam": 148, "itch.io": 63, "Browser": 20, "Mobile": 12, "Roblox": 10, "YouTube": 5})

    def test_paid_prompt_bodies_absent_from_snapshot(self):
        for p in atlas.PROMPT_ITEMS:
            if p["free_sample"]:
                self.assertTrue(p.get("prompt_en"), p["id"])
                self.assertTrue(p.get("negative_rules"), p["id"])
                self.assertTrue(p.get("variables"), p["id"])
                self.assertNotIn("preview_lines", p)
            else:
                self.assertFalse(p.get("prompt_en"), p["id"])
                self.assertNotIn("negative_rules", p)
                self.assertNotIn("variables", p)
                self.assertEqual(len(p.get("preview_lines") or []), 2, p["id"])
                self.assertLessEqual(sum(len(x) for x in p["preview_lines"]), 240, p["id"])
                self.assertEqual(p.get("status"), "Coming soon")
                self.assertIsNotNone(p.get("single_price_usd"), p["id"])

    def test_taxonomy_shape(self):
        self.assertEqual(len(atlas.TOP_CATS), 10)
        for c in atlas.TOP_CATS:
            self.assertEqual(len(c["subcategories"]), 6, c["id"])

    def test_all_catalog_categories_known(self):
        cats = {r["category"] for r in atlas.RESOURCE_ITEMS}
        self.assertEqual(cats, {"ai_platforms", "tools", "assets", "creators"})

    def test_validate_startup(self):
        self.assertEqual(server.validate_startup(), [])


class GameToolTests(unittest.TestCase):
    def test_basic_search_and_shape(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "horror", "platform": "Steam", "limit": 5})
        self.assertEqual(r["status"], "ok")
        self.assertGreater(r["total_matches"], 0)
        self.assertLessEqual(r["returned"], 5)
        for g in r["results"]:
            self.assertEqual(g["platform"], "Steam")
            self.assertTrue(g["url"].startswith("https://"))
            self.assertIn("ai_disclosure_excerpt", g)
            self.assertIn("disclosure_captured", g)
            self.assertIn("summary_en", g)
            self.assertIn("summary_ko", g)

    def test_disclosure_excerpt_is_returned(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "Whispers from the Star", "limit": 3})
        hit = next(g for g in r["results"] if g["id"].startswith("whispers"))
        self.assertTrue(hit["disclosure_captured"])
        self.assertIn("AI-powered conversations", hit["ai_disclosure_excerpt"])
        self.assertTrue(hit["url"].startswith("https://store.steampowered.com/"))

    def test_without_excerpt_is_marked_honestly(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "NULL", "limit": 5})
        null = next(g for g in r["results"] if g["id"] == "null-mere")
        self.assertFalse(null["disclosure_captured"])
        self.assertIsNone(null["ai_disclosure_excerpt"])

    def test_platform_filter_all_values(self):
        for p in atlas.PLATFORM_ORDER:
            r = atlas.call_tool("search_ai_indie_games", {"query": "*", "platform": p, "limit": 50})
            self.assertEqual(r["status"], "ok")
            self.assertGreater(r["total_matches"], 0, p)
            self.assertTrue(all(g["platform"] == p for g in r["results"]))
            self.assertEqual(r["total_matches"], len([g for g in atlas.GAME_ITEMS if g["platform"] == p]))

    def test_platform_aliases(self):
        for alias, canon in [("steam", "Steam"), ("itch", "itch.io"), ("web", "Browser"), ("yt", "YouTube"), ("android", "Mobile")]:
            r = atlas.call_tool("search_ai_indie_games", {"query": "*", "platform": alias, "limit": 2})
            self.assertEqual(r["status"], "ok", alias)
            self.assertEqual(r["filters"]["platform"], canon)

    def test_pricing_filter(self):
        for pricing in atlas.PRICING_ORDER:
            r = atlas.call_tool("search_ai_indie_games", {"query": "*", "pricing": pricing, "limit": 50})
            self.assertEqual(r["status"], "ok")
            self.assertTrue(all(g["pricing"] == pricing for g in r["results"]))
            expected = len([g for g in atlas.GAME_ITEMS if g["pricing"] == pricing])
            self.assertEqual(r["total_matches"], expected)

    def test_year_filter(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "*", "year": 2024, "limit": 50})
        self.assertEqual(r["status"], "ok")
        self.assertGreater(r["total_matches"], 0)
        self.assertTrue(all(g["year"] == 2024 for g in r["results"]))
        r2 = atlas.call_tool("search_ai_indie_games", {"query": "*", "year": "2024", "limit": 50})
        self.assertEqual(r2["total_matches"], r["total_matches"])

    def test_limit_default_and_clamp(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "*"})
        self.assertEqual(r["returned"], 10)
        r = atlas.call_tool("search_ai_indie_games", {"query": "*", "limit": 1})
        self.assertEqual(r["returned"], 1)
        r = atlas.call_tool("search_ai_indie_games", {"query": "*", "limit": 999})
        self.assertEqual(r["returned"], 50)
        r = atlas.call_tool("search_ai_indie_games", {"query": "*", "limit": 0})
        self.assertEqual(r["returned"], 1)

    def test_invalid_arguments(self):
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {})["error"]["code"], "missing_field")
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {"query": 5})["error"]["code"], "invalid_type")
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {"query": "x", "platform": "nope"})["error"]["code"], "invalid_platform")
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {"query": "x", "pricing": "nope"})["error"]["code"], "invalid_pricing")
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {"query": "x", "year": "soon"})["error"]["code"], "invalid_year")
        self.assertEqual(atlas.call_tool("search_ai_indie_games", {"query": "x", "limit": "ten"})["error"]["code"], "invalid_limit")
        e = atlas.call_tool("search_ai_indie_games", {"query": "x", "platform": "nope"})["error"]
        self.assertEqual(e["field"], "platform")
        self.assertEqual(e["valid_values"], atlas.PLATFORM_ORDER)

    def test_loose_match_fallback(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "horror zzzznonexistentword"})
        self.assertEqual(r["status"], "ok")
        self.assertTrue(r["loose_match"])
        self.assertGreater(r["total_matches"], 0)
        r0 = atlas.call_tool("search_ai_indie_games", {"query": "zzzznonexistentword"})
        self.assertEqual(r0["total_matches"], 0)
        self.assertEqual(r0["results"], [])

    def test_korean_query(self):
        r = atlas.call_tool("search_ai_indie_games", {"query": "로블록스", "limit": 5})
        self.assertEqual(r["status"], "ok")
        self.assertGreater(r["total_matches"], 0)

    def test_deterministic(self):
        a = atlas.call_tool("search_ai_indie_games", {"query": "AI companion", "limit": 10})
        b = atlas.call_tool("search_ai_indie_games", {"query": "AI companion", "limit": 10})
        self.assertEqual(json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))


class PromptToolTests(unittest.TestCase):
    def test_free_sample_returns_full_prompt(self):
        r = atlas.call_tool("search_game_prompts", {"query": "cyan vortex", "limit": 3})
        self.assertEqual(r["status"], "ok")
        hit = next(p for p in r["results"] if p["id"] == "VFX-001")
        self.assertTrue(hit["free_sample"])
        self.assertEqual(hit["status"], "free_sample")
        self.assertGreater(len(hit["prompt_en"]), 200)
        self.assertTrue(hit["negative_rules"])
        self.assertTrue(hit["variables"])
        for k in ("id", "title_en", "title_ko", "category", "target_models", "model_groups", "art_style", "tags", "license_note", "commercial_use", "verified_date"):
            self.assertIn(k, hit)

    def test_paid_item_preview_only(self):
        r = atlas.call_tool("search_game_prompts", {"query": "frost nova", "limit": 3})
        hit = next(p for p in r["results"] if p["id"] == "VFX-003")
        self.assertFalse(hit["free_sample"])
        self.assertEqual(hit["status"], "Coming soon")
        self.assertEqual(hit["purchase_status"], "coming_soon")
        self.assertEqual(len(hit["preview_lines"]), 2)
        self.assertNotIn("prompt_en", hit)
        self.assertNotIn("negative_rules", hit)
        self.assertNotIn("variables", hit)
        self.assertNotIn("prompt_body", hit)
        self.assertEqual(hit["price"]["currency"], "USD")
        self.assertEqual(hit["price"]["single_usd"], 3.99)
        self.assertEqual(hit["price"]["pack"]["id"], "pack_vfx_starter")
        self.assertEqual(hit["price"]["pack"]["price_usd"], 14.99)
        self.assertEqual(hit["price"]["mega_bundle_usd"], 39.99)
        self.assertNotIn("url", hit)
        self.assertNotIn("purchase_url", hit)

    def test_no_paid_body_ever_returned(self):
        r = atlas.call_tool("search_game_prompts", {"query": "*", "limit": 50})
        self.assertEqual(r["returned"], 50)
        r2 = atlas.call_tool("search_game_prompts", {"query": "*", "limit": 50, "free_only": False})
        ids = {p["id"] for p in r["results"]} | {p["id"] for p in r2["results"]}
        paid = [p for p in atlas.PROMPT_ITEMS if not p["free_sample"]]
        self.assertTrue(paid)
        for p in r["results"] + r2["results"]:
            if not p["free_sample"]:
                self.assertNotIn("prompt_en", p)
                self.assertLessEqual(sum(len(x) for x in p["preview_lines"]), 240)

    def test_free_only_filter(self):
        r = atlas.call_tool("search_game_prompts", {"query": "*", "free_only": True, "limit": 50})
        self.assertEqual(r["total_matches"], 10)
        self.assertTrue(all(p["free_sample"] for p in r["results"]))
        r2 = atlas.call_tool("search_game_prompts", {"query": "*", "free_only": "true", "limit": 50})
        self.assertEqual(r2["total_matches"], 10)

    def test_category_filter_top_sub_dataset(self):
        top = atlas.call_tool("search_game_prompts", {"query": "*", "category": "vfx", "limit": 50})
        self.assertEqual(top["total_matches"], 12)
        self.assertTrue(all(p["category"]["top"] == "vfx" for p in top["results"]))
        sub = atlas.call_tool("search_game_prompts", {"query": "*", "category": "skill-impact", "limit": 50})
        self.assertEqual(sub["total_matches"], 3)  # 2 taxonomy seeds + 1 keyword-fallback prompt (VFX-010)
        self.assertEqual({p["id"] for p in sub["results"]}, {"VFX-001", "VFX-002", "VFX-010"})
        ds = atlas.call_tool("search_game_prompts", {"query": "*", "category": "vfx_skill_effect", "limit": 50})
        self.assertEqual(ds["total_matches"], 12)

    def test_model_filter(self):
        r = atlas.call_tool("search_game_prompts", {"query": "*", "model": "claude", "limit": 50})
        self.assertGreater(r["total_matches"], 0)
        for p in r["results"]:
            self.assertTrue("claude" in p["model_groups"] or any("claude" in m.lower() for m in p["target_models"]), p["id"])
        r2 = atlas.call_tool("search_game_prompts", {"query": "*", "model": "GPT Image 2", "limit": 50})
        self.assertEqual(r2["filters"]["model"], "gpt-image-2")
        self.assertGreater(r2["total_matches"], 0)

    def test_art_style_filter(self):
        r = atlas.call_tool("search_game_prompts", {"query": "*", "art_style": "pixel", "limit": 50})
        self.assertGreater(r["total_matches"], 0)
        self.assertTrue(all(p["art_style"] == "pixel" for p in r["results"]))
        r2 = atlas.call_tool("search_game_prompts", {"query": "*", "art_style": "pixel art", "limit": 50})
        self.assertEqual(r2["total_matches"], r["total_matches"])

    def test_combined_filters(self):
        r = atlas.call_tool("search_game_prompts", {"query": "vfx", "category": "skill-impact", "model": "gpt-image-2", "art_style": "stylized_3d", "limit": 3})
        self.assertEqual(r["status"], "ok")
        self.assertGreaterEqual(r["total_matches"], 1)
        self.assertTrue(all(p["art_style"] == "stylized_3d" for p in r["results"]))

    def test_invalid_filters(self):
        self.assertEqual(atlas.call_tool("search_game_prompts", {"query": "x", "category": "nope"})["error"]["code"], "invalid_category")
        self.assertEqual(atlas.call_tool("search_game_prompts", {"query": "x", "art_style": "cubism"})["error"]["code"], "invalid_art_style")
        self.assertEqual(atlas.call_tool("search_game_prompts", {})["error"]["code"], "missing_field")
        self.assertEqual(atlas.call_tool("search_game_prompts", {"query": "x", "limit": -3})["status"], "ok")

    def test_korean_query(self):
        r = atlas.call_tool("search_game_prompts", {"query": "캐릭터", "limit": 5})
        self.assertEqual(r["status"], "ok")
        self.assertGreater(r["total_matches"], 0)

    def test_dataset_meta_flags(self):
        r = atlas.call_tool("search_game_prompts", {"query": "vfx"})
        self.assertEqual(r["dataset"]["total_prompts"], 105)
        self.assertEqual(r["dataset"]["free_samples"], 10)
        self.assertEqual(r["dataset"]["checkout_status"], "coming_soon")
        self.assertFalse(r["dataset"]["paid_prompt_bodies_included"])
        self.assertTrue(r["honest_notes"])

    def test_deterministic(self):
        a = atlas.call_tool("search_game_prompts", {"query": "pixel", "limit": 7})
        b = atlas.call_tool("search_game_prompts", {"query": "pixel", "limit": 7})
        self.assertEqual(json.dumps(a, ensure_ascii=False), json.dumps(b, ensure_ascii=False))


class CategoryToolTests(unittest.TestCase):
    def test_full_tree(self):
        r = atlas.call_tool("list_prompt_categories", {})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["total_top_categories"], 10)
        self.assertEqual(r["total_subcategories"], 60)
        self.assertEqual(r["total_prompts"], 105)
        self.assertEqual(r["free_samples"], 10)
        self.assertEqual(r["returned_top_categories"], 10)
        self.assertEqual(sum(len(c["subcategories"]) for c in r["top_categories"]), 60)
        for c in r["top_categories"]:
            for k in ("id", "slug", "title_en", "title_ko", "tagline_ko", "description_ko", "prompt_count", "free_sample_count", "subcategories"):
                self.assertIn(k, c)
            for s in c["subcategories"]:
                for k in ("id", "title_en", "title_ko", "description_ko", "search_keywords", "prompt_count", "free_sample_count", "free_sample_ids"):
                    self.assertIn(k, s)

    def test_single_top(self):
        r = atlas.call_tool("list_prompt_categories", {"top_category": "vfx"})
        self.assertEqual(r["returned_top_categories"], 1)
        c = r["top_categories"][0]
        self.assertEqual(c["id"], "vfx")
        self.assertEqual(len(c["subcategories"]), 6)
        self.assertEqual(c["prompt_count"], 12)
        self.assertEqual(c["free_sample_count"], 2)

    def test_by_title_and_sub(self):
        r = atlas.call_tool("list_prompt_categories", {"top_category": "VFX & Skill Effects"})
        self.assertEqual(r["top_categories"][0]["id"], "vfx")
        r2 = atlas.call_tool("list_prompt_categories", {"top_category": "skill-impact"})
        self.assertEqual(r2["top_categories"][0]["id"], "vfx")
        self.assertEqual(r2["matched_subcategory"], "skill-impact")
        self.assertEqual(r2["top_category"], "vfx")

    def test_unknown(self):
        r = atlas.call_tool("list_prompt_categories", {"top_category": "nope"})
        self.assertEqual(r["status"], "error")
        self.assertEqual(r["error"]["code"], "invalid_top_category")
        self.assertEqual(r["error"]["valid_values"], [c["id"] for c in atlas.TOP_CATS])

    def test_all_alias(self):
        r = atlas.call_tool("list_prompt_categories", {"top_category": "all"})
        self.assertEqual(r["returned_top_categories"], 10)


class ResourceToolTests(unittest.TestCase):
    def test_full_and_featured(self):
        r = atlas.call_tool("get_build_resources", {"limit": 5})
        self.assertEqual(r["status"], "ok")
        self.assertEqual(r["total_matches"], 64)
        self.assertEqual(r["returned"], 5)
        self.assertTrue(all(x["featured"] for x in r["results"]))

    def test_categories(self):
        for cat, n in [("ai_platforms", 14), ("tools", 16), ("assets", 18), ("creators", 16)]:
            r = atlas.call_tool("get_build_resources", {"category": cat, "limit": 50})
            self.assertEqual(r["total_matches"], n, cat)
            self.assertTrue(all(x["category"] == cat for x in r["results"]))
        r = atlas.call_tool("get_build_resources", {"category": "youtube", "limit": 5})
        self.assertEqual(r["filters"]["category"], "creators")

    def test_query(self):
        r = atlas.call_tool("get_build_resources", {"query": "godot", "limit": 5})
        self.assertGreater(r["total_matches"], 0)
        self.assertEqual(r["results"][0]["id"], "godot")

    def test_invalid(self):
        self.assertEqual(atlas.call_tool("get_build_resources", {"category": "nope"})["error"]["code"], "invalid_category")
        self.assertEqual(atlas.call_tool("get_build_resources", {"query": 12})["error"]["code"], "invalid_type")

    def test_unknown_tool(self):
        r = atlas.call_tool("nonexistent", {})
        self.assertEqual(r["status"], "error")
        self.assertEqual(r["error"]["code"], "unknown_tool")


class HttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd, cls.base = _start_server()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_health(self):
        st, h, b = _req(self.base + "/health")
        self.assertEqual(st, 200)
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")
        d = _json(b)
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["service"], "ai-game-atlas")
        self.assertEqual(d["tools"], atlas.TOOL_NAMES)
        self.assertEqual(d["dataset"]["games"], 258)
        self.assertEqual(d["dataset"]["prompts"], 105)
        self.assertEqual(d["free_calls_per_day"], 1000)
        self.assertEqual(d["upgrade_mode"], "off")
        self.assertFalse(d["paid_plans"])
        self.assertFalse(d["checkout_links"])
        self.assertEqual(d["auth"], "none")
        self.assertTrue(d["cors"])

    def test_llms_txt(self):
        st, h, b = _req(self.base + "/llms.txt")
        self.assertEqual(st, 200)
        self.assertIn("text/plain", h.get("Content-Type", ""))
        t = b.decode("utf-8")
        for name in atlas.TOOL_NAMES:
            self.assertIn(name, t)
        self.assertIn("/openapi.json", t)
        self.assertIn("Coming soon", t)
        self.assertIn("PlayForge", t)
        self.assertIn("https://imloveleejoy-code.github.io/playforge/", t)

    def test_server_card(self):
        st, h, b = _req(self.base + "/.well-known/mcp/server-card.json")
        self.assertEqual(st, 200)
        d = _json(b)
        self.assertEqual(d["name"], "ai-game-atlas")
        self.assertEqual(d["brand"], "PlayForge")
        self.assertEqual(d["title"], "PlayForge — AI Game Atlas MCP")
        self.assertEqual(d["links"]["website"], "https://imloveleejoy-code.github.io/playforge/")
        self.assertEqual(d["version"], "1.0.0")
        self.assertEqual(d["endpoint"], "/mcp")
        self.assertEqual(d["transport"], "streamable-http")
        self.assertEqual(len(d["tools"]), 4)
        self.assertEqual(d["discovery"]["openapi"], "/openapi.json")
        self.assertEqual(d["free_plan"]["upgrade_mode"], "off")
        self.assertFalse(d["free_plan"]["paid_plans"])
        self.assertEqual(d["dataset"]["games"], 258)

    def test_openapi(self):
        st, h, b = _req(self.base + "/openapi.json")
        self.assertEqual(st, 200)
        o = _json(b)
        self.assertEqual(o["openapi"], "3.1.0")
        self.assertIn("PlayForge", o["info"]["title"])
        self.assertEqual(o["externalDocs"]["url"], "https://imloveleejoy-code.github.io/playforge/")
        self.assertEqual(o["servers"][0]["url"], self.base)
        self.assertEqual(set(o["paths"]), {f"/api/{n}" for n in atlas.TOOL_NAMES})
        for name, p in o["paths"].items():
            post = p["post"]
            self.assertEqual(post["operationId"], name.split("/")[-1])
            self.assertLessEqual(len(post["description"]), 300)
            self.assertIn("requestBody", post)
            self.assertIn("200", post["responses"])
        schemas = o["components"]["schemas"]
        self.assertIn("search_ai_indie_games_Request", schemas)
        self.assertEqual(schemas["search_ai_indie_games_Request"]["required"], ["query"])
        self.assertEqual(schemas["search_game_prompts_Request"]["required"], ["query"])
        self.assertNotIn("required", schemas["get_build_resources_Request"])

    def test_index_html_and_json(self):
        st, h, b = _req(self.base + "/", headers={"Accept": "text/html,application/xhtml+xml"})
        self.assertEqual(st, 200)
        self.assertIn("text/html", h.get("Content-Type", ""))
        self.assertIn(b"AI Game Atlas MCP", b)
        st, h, b = _req(self.base + "/?format=json")
        self.assertEqual(st, 200)
        self.assertEqual(_json(b)["service"], "ai-game-atlas")
        st, h, b = _req(self.base + "/", headers={"Accept": "application/json"})
        self.assertEqual(_json(b)["service"], "ai-game-atlas")

    def test_robots_and_404(self):
        st, _, b = _req(self.base + "/robots.txt")
        self.assertEqual(st, 200)
        self.assertIn(b"Allow: /", b)
        st, _, _ = _req(self.base + "/nope")
        self.assertEqual(st, 404)

    def test_options_cors(self):
        st, h, _ = _req(self.base + "/mcp", method="OPTIONS")
        self.assertEqual(st, 204)
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")
        self.assertIn("POST", h.get("Access-Control-Allow-Methods", ""))
        self.assertIn("Mcp-Protocol-Version", h.get("Access-Control-Allow-Headers", ""))

    def test_get_mcp_info(self):
        st, _, b = _req(self.base + "/mcp")
        self.assertEqual(st, 200)
        self.assertEqual(_json(b)["service"], "ai-game-atlas")

    def test_delete_mcp(self):
        st, h, _ = _req(self.base + "/mcp", method="DELETE")
        self.assertEqual(st, 204)
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")

    def test_initialize(self):
        st, h, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                                                       "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}})
        self.assertEqual(st, 200)
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")
        d = _json(b)
        self.assertEqual(d["jsonrpc"], "2.0")
        self.assertEqual(d["id"], 1)
        r = d["result"]
        self.assertEqual(r["protocolVersion"], "2025-03-26")
        self.assertEqual(r["serverInfo"], {"name": "ai-game-atlas", "version": "1.0.0"})
        self.assertIn("tools", r["capabilities"])
        self.assertIn("search_ai_indie_games", r["instructions"])

    def test_initialize_echoes_other_protocol_versions(self):
        for pv in server.PROTOCOL_VERSIONS:
            st, h, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 2, "method": "initialize", "params": {"protocolVersion": pv}})
            self.assertEqual(st, 200)
            self.assertEqual(_json(b)["result"]["protocolVersion"], pv)
            self.assertEqual(h.get("MCP-Protocol-Version"), pv)

    def test_notifications_are_202(self):
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "method": "notifications/initialized"})
        self.assertEqual(st, 202)
        self.assertEqual(b, b"")

    def test_ping(self):
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": "p", "method": "ping"})
        self.assertEqual(st, 200)
        self.assertEqual(_json(b)["result"], {})
        self.assertEqual(_json(b)["id"], "p")

    def test_tools_list(self):
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 3, "method": "tools/list"})
        d = _json(b)
        tools = d["result"]["tools"]
        self.assertEqual([t["name"] for t in tools], atlas.TOOL_NAMES)
        for t in tools:
            self.assertIn("description", t)
            self.assertEqual(t["inputSchema"]["type"], "object")
            self.assertTrue(t["annotations"]["readOnlyHint"])
            self.assertFalse(t["annotations"]["destructiveHint"])
            self.assertTrue(t["annotations"]["idempotentHint"])
            self.assertEqual(t["outputSchema"]["type"], "object")

    def _call(self, name, arguments, rid=10, headers=None):
        return _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": rid, "method": "tools/call",
                                                   "params": {"name": name, "arguments": arguments}}, headers=headers)

    def test_tools_call_all_four(self):
        cases = [
            ("search_ai_indie_games", {"query": "AI companion", "platform": "Steam", "limit": 3}),
            ("search_game_prompts", {"query": "frost nova", "limit": 3}),
            ("list_prompt_categories", {"top_category": "vfx"}),
            ("get_build_resources", {"category": "creators", "limit": 3}),
        ]
        for name, args in cases:
            st, h, b = self._call(name, args)
            self.assertEqual(st, 200, name)
            d = _json(b)
            res = d["result"]
            self.assertFalse(res["isError"], name)
            sc = res["structuredContent"]
            self.assertEqual(sc["status"], "ok", name)
            self.assertEqual(sc["tool"], name)
            self.assertEqual(json.loads(res["content"][0]["text"])["status"], "ok")
            self.assertIn("X-Free-Quota-Remaining", h, name)

    def test_tools_call_error_is_not_protocol_error(self):
        st, _, b = self._call("search_game_prompts", {"query": "x", "category": "nope"})
        self.assertEqual(st, 200)
        res = _json(b)["result"]
        self.assertTrue(res["isError"])
        self.assertEqual(res["structuredContent"]["error"]["code"], "invalid_category")

    def test_tools_call_unknown_tool(self):
        st, _, b = self._call("nope", {})
        self.assertEqual(st, 200)
        self.assertEqual(_json(b)["error"]["code"], -32602)

    def test_tools_call_missing_name_and_bad_arguments(self):
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {}})
        self.assertEqual(_json(b)["error"]["code"], -32602)
        st, _, b = self._call("search_ai_indie_games", [1, 2])
        self.assertEqual(_json(b)["error"]["code"], -32602)

    def test_unknown_method_ping_and_parse_errors(self):
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 5, "method": "resources/list"})
        self.assertEqual(_json(b)["error"]["code"], -32601)
        st, _, b = _req(self.base + "/mcp", "POST", raw_body="not json", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        self.assertEqual(_json(b)["error"]["code"], -32700)
        st, _, b = _req(self.base + "/mcp", "POST", [])
        self.assertEqual(st, 400)
        self.assertEqual(_json(b)["error"]["code"], -32600)
        st, _, b = _req(self.base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 6})
        self.assertEqual(_json(b)["error"]["code"], -32600)

    def test_batch(self):
        batch = [
            {"jsonrpc": "2.0", "id": 1, "method": "ping"},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ]
        st, _, b = _req(self.base + "/mcp", "POST", batch)
        self.assertEqual(st, 200)
        d = _json(b)
        self.assertEqual(len(d), 2)
        self.assertEqual(d[0]["id"], 1)
        self.assertEqual(d[1]["id"], 2)

    def test_post_other_path_404(self):
        st, _, b = _req(self.base + "/other", "POST", {"jsonrpc": "2.0", "id": 1, "method": "ping"})
        self.assertEqual(st, 404)


class RestApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.httpd, cls.base = _start_server()

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def test_post_all_four(self):
        st, h, b = _req(self.base + "/api/search_ai_indie_games", "POST", {"query": "horror", "platform": "Steam", "limit": 2})
        self.assertEqual(st, 200)
        d = _json(b)
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["returned"], 2)
        self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")
        st, _, b = _req(self.base + "/api/search_game_prompts", "POST", {"query": "frost nova"})
        self.assertEqual(_json(b)["results"][0]["status"], "Coming soon")
        st, _, b = _req(self.base + "/api/list_prompt_categories", "POST", {"top_category": "audio"})
        self.assertEqual(_json(b)["top_categories"][0]["id"], "audio")
        st, _, b = _req(self.base + "/api/get_build_resources", "POST", {"query": "godot"})
        self.assertEqual(_json(b)["results"][0]["id"], "godot")

    def test_get_with_query_string(self):
        st, _, b = _req(self.base + "/api/search_ai_indie_games?query=horror&platform=Steam&limit=2")
        self.assertEqual(st, 200)
        d = _json(b)
        self.assertEqual(d["status"], "ok")
        self.assertEqual(d["returned"], 2)
        st, _, b = _req(self.base + "/api/search_game_prompts?query=*&free_only=true&limit=50")
        self.assertEqual(_json(b)["total_matches"], 10)
        st, _, b = _req(self.base + "/api/list_prompt_categories?top_category=vfx")
        self.assertEqual(_json(b)["returned_top_categories"], 1)

    def test_validation_error_400(self):
        st, _, b = _req(self.base + "/api/search_ai_indie_games", "POST", {"query": "x", "platform": "nope"})
        self.assertEqual(st, 400)
        d = _json(b)
        self.assertEqual(d["status"], "error")
        self.assertEqual(d["error"]["code"], "invalid_platform")

    def test_invalid_json_400(self):
        st, _, b = _req(self.base + "/api/search_game_prompts", "POST", raw_body="{bad", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        self.assertEqual(_json(b)["error"]["code"], "invalid_json")
        st, _, b = _req(self.base + "/api/search_game_prompts", "POST", raw_body="[1,2]", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 400)
        self.assertEqual(_json(b)["error"]["code"], "invalid_arguments")

    def test_unknown_tool_404(self):
        st, _, b = _req(self.base + "/api/nope", "POST", {})
        self.assertEqual(st, 404)
        self.assertEqual(_json(b)["error"]["code"], "unknown_tool")
        st, _, _ = _req(self.base + "/api/nope")
        self.assertEqual(st, 404)

    def test_empty_body_is_missing_field(self):
        st, _, b = _req(self.base + "/api/get_build_resources", "POST", raw_body="", headers={"Content-Type": "application/json"})
        self.assertEqual(st, 200)
        self.assertEqual(_json(b)["total_matches"], 64)


class QuotaAndRateLimitTests(unittest.TestCase):
    def test_free_daily_quota_mcp(self):
        httpd, base = _start_server(free_calls=2)
        try:
            headers = {"X-Client-Key": "tester-a", "Content-Type": "application/json"}
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "list_prompt_categories", "arguments": {}}}
            for i in range(2):
                st, h, b = _req(base + "/mcp", "POST", body, headers=headers)
                self.assertEqual(st, 200, i)
                self.assertFalse(_json(b)["result"]["isError"])
                self.assertEqual(h.get("X-Free-Quota-Remaining"), str(1 - i))
            st, h, b = _req(base + "/mcp", "POST", body, headers=headers)
            self.assertEqual(st, 429)
            self.assertIn("Retry-After", h)
            d = _json(b)
            self.assertEqual(d["error"]["code"], server.QUOTA_JSONRPC_CODE)
            self.assertEqual(d["error"]["data"]["code"], "free_quota_exceeded")
            self.assertEqual(d["error"]["data"]["remaining"], 0)
            self.assertTrue(d["error"]["data"]["resets_at"].endswith("Z"))
            self.assertEqual(h.get("Access-Control-Allow-Origin"), "*")
            # initialize/tools/list never consume quota
            st, _, _ = _req(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 9, "method": "tools/list"}, headers={"X-Client-Key": "tester-a"})
            self.assertEqual(st, 200)
            # another client key has its own quota
            st, _, b = _req(base + "/mcp", "POST", body, headers={"X-Client-Key": "tester-b"})
            self.assertEqual(st, 200)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_free_daily_quota_rest(self):
        httpd, base = _start_server(free_calls=1)
        try:
            st, _, b = _req(base + "/api/list_prompt_categories", "POST", {}, headers={"X-Client-Key": "rest-a"})
            self.assertEqual(st, 200)
            st, h, b = _req(base + "/api/list_prompt_categories", "POST", {}, headers={"X-Client-Key": "rest-a"})
            self.assertEqual(st, 429)
            d = _json(b)
            self.assertEqual(d["status"], "error")
            self.assertEqual(d["error"]["code"], "free_quota_exceeded")
            self.assertEqual(d["error"]["limit"], 1)
            self.assertIn("Retry-After", h)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_rate_limit_mcp(self):
        httpd, base = _start_server(free_calls=1000, rate_max=2, rate_enabled=True, window=60.0)
        try:
            body = {"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "list_prompt_categories", "arguments": {}}}
            for _ in range(2):
                st, _, _ = _req(base + "/mcp", "POST", body)
                self.assertEqual(st, 200)
            st, h, b = _req(base + "/mcp", "POST", body)
            self.assertEqual(st, 429)
            self.assertEqual(_json(b)["error"]["code"], server.RATE_LIMIT_JSONRPC_CODE)
            self.assertEqual(_json(b)["error"]["data"]["code"], "rate_limited")
            self.assertIn("Retry-After", h)
            # tools/list is not rate limited
            st, _, _ = _req(base + "/mcp", "POST", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
            self.assertEqual(st, 200)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_rate_limit_rest(self):
        httpd, base = _start_server(free_calls=1000, rate_max=1, rate_enabled=True, window=60.0)
        try:
            st, _, _ = _req(base + "/api/list_prompt_categories", "POST", {})
            self.assertEqual(st, 200)
            st, h, b = _req(base + "/api/list_prompt_categories", "POST", {})
            self.assertEqual(st, 429)
            self.assertEqual(_json(b)["error"]["code"], "rate_limited")
            self.assertIn("Retry-After", h)
        finally:
            httpd.shutdown()
            httpd.server_close()

    def test_quota_unlimited_when_zero(self):
        q = server.FreeDailyQuota(0)
        for _ in range(50):
            self.assertTrue(q.check_and_consume("k")["allowed"])


class ConfigTests(unittest.TestCase):
    def test_upgrade_mode_fixed_off(self):
        self.assertEqual(server.UPGRADE_MODE, "off")
        cfg = server.Config()
        plan = server.build_free_plan(cfg)
        self.assertFalse(plan["paid_plans"])
        self.assertFalse(plan["checkout_links"])
        self.assertEqual(plan["upgrade_mode"], "off")
        self.assertEqual(plan["auth"], "none")

    def test_default_quota_is_20(self):
        import os
        old = os.environ.pop("FREE_CALLS_PER_DAY", None)
        try:
            cfg = server.Config()
            self.assertEqual(cfg.free_calls_per_day, 20)
        finally:
            if old is not None:
                os.environ["FREE_CALLS_PER_DAY"] = old

    def test_static_snapshots_in_sync(self):
        cfg = server.Config()
        llms = (PROJECT / "llms.txt").read_text(encoding="utf-8")
        card = json.loads((PROJECT / "server-card.json").read_text(encoding="utf-8"))
        self.assertEqual(llms, server.build_llms_txt(cfg))
        self.assertEqual(card, server.build_server_card(cfg))


if __name__ == "__main__":
    unittest.main(verbosity=2)
