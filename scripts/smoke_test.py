#!/usr/bin/env python3
"""Live/local HTTP smoke test for the AI Game Atlas MCP server.

Usage:
  python3 scripts/smoke_test.py --base http://127.0.0.1:8080
  python3 scripts/smoke_test.py --base https://ai-game-atlas-mcp.onrender.com --out deploy-evidence

Saves raw responses + summary.json into --out (if given) and exits non-zero on any failure.
Cold Render Free instances can take ~50 s on the first request, so the first call retries.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

TOOLS = ["search_ai_indie_games", "search_game_prompts", "list_prompt_categories", "get_build_resources"]


class Headers(dict):
    """Case-insensitive header mapping (Render's proxy lower-cases some header names)."""

    def __init__(self, items):
        super().__init__((str(k).lower(), v) for k, v in dict(items).items())

    def get(self, key, default=None):
        return super().get(str(key).lower(), default)

    def __getitem__(self, key):
        return super().__getitem__(str(key).lower())


def _req(url, method="GET", payload=None, headers=None, raw_body=None, timeout=90):
    hdrs = {"Accept": "application/json, text/event-stream", "User-Agent": "ai-game-atlas-smoke/1.0"}
    if headers:
        hdrs.update(headers)
    data = None
    if raw_body is not None:
        data = raw_body if isinstance(raw_body, bytes) else raw_body.encode("utf-8")
    elif payload is not None:
        data = json.dumps(payload).encode("utf-8")
        hdrs.setdefault("Content-Type", "application/json")
    req = urllib.request.Request(url, data=data, method=method, headers=hdrs)
    t0 = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            return resp.status, Headers(resp.headers), body, time.time() - t0
    except urllib.error.HTTPError as e:
        body = e.read()
        return e.code, Headers(e.headers), body, time.time() - t0


def _json(body):
    return json.loads(body.decode("utf-8")) if body else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--client-key", default="smoke-" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ"))
    ap.add_argument("--cold-retries", type=int, default=2)
    args = ap.parse_args()
    base = args.base.rstrip("/")
    out = Path(args.out) if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)

    results = []
    raw = {}

    def record(name, ok, status, elapsed, detail="", body=None, headers=None):
        results.append({"name": name, "ok": bool(ok), "http": status, "seconds": round(elapsed, 3), "detail": detail})
        if out is not None:
            if body is not None:
                slug = re.sub(r"[^a-zA-Z0-9._-]+", "_", name).strip("_")
                (out / f"{slug}.raw").write_bytes(body)
            if headers is not None:
                keep = {k: v for k, v in headers.items() if k.lower().startswith(("content-type", "access-control", "retry-after", "x-free", "mcp-"))}
                raw[name] = {"http": status, "seconds": round(elapsed, 3), "headers": keep}
        print(f"[{'PASS' if ok else 'FAIL'}] {name:<44} HTTP {status}  {elapsed:6.2f}s  {detail}")

    # first call with cold-start retry
    for attempt in range(args.cold_retries + 1):
        st, h, b, el = _req(base + "/health")
        if st == 200:
            break
        time.sleep(5)
    d = _json(b) or {}
    ok = (st == 200 and d.get("status") == "ok" and d.get("service") == "ai-game-atlas"
          and d.get("dataset", {}).get("games") == 258 and d.get("dataset", {}).get("prompts") == 105
          and d.get("tools") == TOOLS and d.get("upgrade_mode") == "off"
          and h.get("Access-Control-Allow-Origin") == "*")
    if out is not None:
        (out / "health.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    record("GET /health", ok, st, el, f"status={d.get('status')} tools={len(d.get('tools', []))} free={d.get('free_calls_per_day')} upgrade={d.get('upgrade_mode')}", b, h)

    st, h, b, el = _req(base + "/llms.txt")
    t = b.decode("utf-8", "replace")
    ok = st == 200 and all(x in t for x in TOOLS) and "/openapi.json" in t and "PlayForge" in t
    if out is not None:
        (out / "llms.txt").write_text(t, encoding="utf-8")
    record("GET /llms.txt", ok, st, el, f"{len(b):,} B", None, h)

    st, h, b, el = _req(base + "/.well-known/mcp/server-card.json")
    d = _json(b) or {}
    ok = (st == 200 and d.get("name") == "ai-game-atlas" and d.get("brand") == "PlayForge"
          and len(d.get("tools", [])) == 4 and d.get("discovery", {}).get("openapi") == "/openapi.json"
          and d.get("links", {}).get("website") == "https://imloveleejoy-code.github.io/playforge/")
    if out is not None:
        (out / "server-card.json").write_text(b.decode("utf-8"), encoding="utf-8")
    record("GET /.well-known/mcp/server-card.json", ok, st, el, f"name={d.get('name')} brand={d.get('brand')} tools={len(d.get('tools', []))}", None, h)

    st, h, b, el = _req(base + "/openapi.json")
    d = _json(b) or {}
    ok = (st == 200 and d.get("openapi", "").startswith("3.1") and set(d.get("paths", {})) == {f"/api/{n}" for n in TOOLS}
          and "PlayForge" in d.get("info", {}).get("title", ""))
    if out is not None:
        (out / "openapi.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    record("GET /openapi.json", ok, st, el, f"openapi={d.get('openapi')} paths={len(d.get('paths', {}))}", None, h)

    st, h, b, el = _req(base + "/", headers={"Accept": "text/html"})
    ok = st == 200 and b"PlayForge" in b and b"AI Game Atlas MCP" in b
    record("GET / (HTML)", ok, st, el, f"{len(b):,} B", None, h)

    st, h, b, el = _req(base + "/mcp", method="OPTIONS")
    ok = st == 204 and h.get("Access-Control-Allow-Origin") == "*"
    record("OPTIONS /mcp (CORS preflight)", ok, st, el, f"ACAO={h.get('Access-Control-Allow-Origin')}", None, h)

    client_headers = {"X-Client-Key": args.client_key}

    def mcp(name, payload, headers=None, file_base=None):
        hh = dict(client_headers)
        if headers:
            hh.update(headers)
        st, h, b, el = _req(base + "/mcp", "POST", payload, headers=hh)
        if out is not None and file_base:
            (out / f"{file_base}.json").write_text(json.dumps({"http": st, "headers": {k: v for k, v in h.items() if k.lower().startswith(("content-type", "access-control", "x-free", "mcp-", "retry-after"))}, "body": _json(b)}, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        return st, h, b, el

    st, h, b, el = mcp("init", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "smoke-test", "version": "1.0"}}}, file_base="mcp-initialize")
    d = _json(b) or {}
    r = d.get("result", {})
    ok = st == 200 and r.get("serverInfo", {}).get("name") == "ai-game-atlas" and "tools" in r.get("capabilities", {})
    record("POST /mcp initialize", ok, st, el, f"protocolVersion={r.get('protocolVersion')} server={r.get('serverInfo', {}).get('name')} {r.get('serverInfo', {}).get('version')}", None, h)

    st, h, b, el = mcp("notif", {"jsonrpc": "2.0", "method": "notifications/initialized"})
    record("POST /mcp notifications/initialized", st == 202 and b == b"", st, el, "202 empty body", None, h)

    st, h, b, el = mcp("toolslist", {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, file_base="mcp-tools-list")
    d = _json(b) or {}
    names = [t.get("name") for t in d.get("result", {}).get("tools", [])]
    record("POST /mcp tools/list", st == 200 and names == TOOLS, st, el, f"tools={names}", None, h)

    calls = [
        ("search_ai_indie_games", {"query": "AI companion", "platform": "Steam", "limit": 3}),
        ("search_game_prompts", {"query": "frost nova", "limit": 3}),
        ("list_prompt_categories", {"top_category": "vfx"}),
        ("get_build_resources", {"category": "creators", "limit": 3}),
    ]
    for i, (name, arguments) in enumerate(calls):
        st, h, b, el = mcp(name, {"jsonrpc": "2.0", "id": 10 + i, "method": "tools/call", "params": {"name": name, "arguments": arguments}}, file_base=f"mcp-tool-{name}")
        d = _json(b) or {}
        res = d.get("result", {})
        sc = res.get("structuredContent", {})
        detail = f"status={sc.get('status')} returned={sc.get('returned')} total={sc.get('total_matches')}"
        if name == "search_game_prompts" and sc.get("results"):
            first = sc["results"][0]
            detail += f" first={first.get('id')} prompt_state={first.get('status')}"
        record(f"POST /mcp tools/call {name}", st == 200 and res.get("isError") is False and sc.get("status") == "ok", st, el, detail, None, h)

    st, h, b, el = mcp("toolerr", {"jsonrpc": "2.0", "id": 20, "method": "tools/call", "params": {"name": "search_game_prompts", "arguments": {"query": "x", "category": "nope"}}}, file_base="mcp-tool-error")
    d = _json(b) or {}
    res = d.get("result", {})
    ok = st == 200 and res.get("isError") is True and res.get("structuredContent", {}).get("error", {}).get("code") == "invalid_category"
    record("POST /mcp tools/call invalid args", ok, st, el, f"isError={res.get('isError')} code={res.get('structuredContent', {}).get('error', {}).get('code')}", None, h)

    rest_calls = [
        ("search_ai_indie_games", {"query": "horror", "platform": "Steam", "limit": 2}),
        ("search_game_prompts", {"query": "pixel", "limit": 2}),
        ("list_prompt_categories", {}),
        ("get_build_resources", {"query": "godot", "limit": 2}),
    ]
    for name, payload in rest_calls:
        st, h, b, el = _req(base + f"/api/{name}", "POST", payload, headers=dict(client_headers))
        d = _json(b) or {}
        ok = st == 200 and d.get("status") == "ok"
        if out is not None:
            (out / f"api-{name}.json").write_text(json.dumps(d, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        record(f"POST /api/{name}", ok, st, el, f"status={d.get('status')} returned={d.get('returned')}", None, h)

    st, h, b, el = _req(base + "/api/list_prompt_categories?top_category=vfx", headers=dict(client_headers))
    d = _json(b) or {}
    record("GET /api/list_prompt_categories?top_category=vfx", st == 200 and d.get("returned_top_categories") == 1, st, el, f"returned={d.get('returned_top_categories')} subs={len(d.get('top_categories', [{}])[0].get('subcategories', []))}", None, h)

    st, h, b, el = _req(base + "/api/search_ai_indie_games", "POST", {"query": "x", "platform": "nope"}, headers=dict(client_headers))
    d = _json(b) or {}
    record("POST /api/search_ai_indie_games invalid (400)", st == 400 and d.get("error", {}).get("code") == "invalid_platform", st, el, f"code={d.get('error', {}).get('code')}", None, h)

    st, h, b, el = _req(base + "/nope")
    record("GET /nope (404)", st == 404, st, el, "", None, h)

    st, h, b, el = _req(base + "/mcp", method="DELETE", headers=dict(client_headers))
    record("DELETE /mcp (204)", st == 204, st, el, "", None, h)

    passed = sum(1 for r in results if r["ok"])
    failed = [r for r in results if not r["ok"]]
    summary = {
        "base": base,
        "checked_at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "client_key": args.client_key,
        "total": len(results),
        "passed": passed,
        "failed": len(failed),
        "checks": results,
    }
    if out is not None:
        (out / "summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        (out / "response_headers.json").write_text(json.dumps(raw, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    print(f"\n{passed}/{len(results)} checks passed" + (f" — FAILED: {[r['name'] for r in failed]}" if failed else ""))
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())
