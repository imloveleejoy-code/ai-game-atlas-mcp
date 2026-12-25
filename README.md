# PlayForge — AI Game Atlas MCP

> **PlayForge** (예정 사이트: https://imloveleejoy-code.github.io/playforge/)의 AI 인디게임·게임 프롬프트 MCP. AI가 만든 인디게임 258개 + 게임 제작 오리지널 프롬프트 105종(무료 샘플 10 · 유료 95) + 60개 프롬프트 카테고리 + Build Your Own 리소스 64개를 **ChatGPT · Claude · Cursor · Gemini CLI**에 연결해 바로 검색하는 무료 MCP 서버.
> Python **stdlib only** · 네트워크 호출 0 · LLM 0 · 결정론 · **$0** (Render Free) · 인증 없음 · 개인정보 0.

**정직한 상태 (2026-12-24):** 로컬 테스트 **75/75 PASS**, `$0` 지출, 유료 플랜·결제 링크 없음(`UPGRADE_MODE=off`). 무료 **20 tool calls / client key / UTC day**, 인증·API 키 없음. 낯선 사용자 사용 수는 아직 집계 전입니다.

- ChatGPT 연결 가이드 → [CONNECT_GPT.md](CONNECT_GPT.md)
- 배포 기록 → [DEPLOY_STATUS.md](DEPLOY_STATUS.md)

## Live endpoint

- MCP (Streamable HTTP, JSON-RPC 2.0, stateless): `https://ai-game-atlas-mcp.onrender.com/mcp`
- Health: `https://ai-game-atlas-mcp.onrender.com/health`
- OpenAPI 3.1 (Custom GPT Actions / OpenAPI clients): `https://ai-game-atlas-mcp.onrender.com/openapi.json`
- Agent guide: `https://ai-game-atlas-mcp.onrender.com/llms.txt`
- Server card: `https://ai-game-atlas-mcp.onrender.com/.well-known/mcp/server-card.json`
- REST mirror: `POST /api/search_ai_indie_games`, `/api/search_game_prompts`, `/api/list_prompt_categories`, `/api/get_build_resources`
- Render Free 인스턴스는 15분 무트래픽 시 절전(첫 응답 ~50초).

## Data (read-only snapshot, verified 2026-12-24)

| Source | Count | Notes |
| --- | --- | --- |
| `projects/ai-game-atlas/data/catalog.json` → `ai_games` | **258** | Steam 148 · itch.io 63 · Browser 20 · Mobile 12 · Roblox 10 · YouTube 5. 230개는 스토어 페이지의 AI 고지 원문(`ai_disclosure_excerpt`) 포함, 28개는 `disclosure_captured:false`로 정직 표기. |
| `projects/ai-game-atlas/data/catalog.json` → Build Your Own | **64** | AI game platforms 14 · dev toolkits & hubs 16 · asset stores & packs 18 · YouTube creators 16. |
| `projects/ai-game-atlas-research/prompts/game_prompt_examples_v2.json` | **105** | 100% 오리지널 템플릿. `free_sample: true` 10종은 전체 `prompt_en` + `negative_rules` + `variables` 반환. 유료 95종은 **2줄 미리보기 + 표시 가격 + `Coming soon`**만 반환하며 본문·negative rules·variables는 스냅샷에도 넣지 않음. |
| `projects/ai-game-atlas-research/prompts/taxonomy.json` | **10 × 6 = 60** | 대분류 10 × 소분류 6 카테고리, 검색 키워드·시드 프롬프트 ID·무료 샘플 ID 포함. |

원본 폴더는 **읽기만** 했고, 모든 산출물은 `projects/ai-game-atlas-mcp/` 안에만 있습니다. 스냅샷 재빌드: `python3 scripts/build_data.py`.

## Tools (4 — deterministic, read-only, no LLM, no network)

| Tool | Arguments | What it does |
| --- | --- | --- |
| `search_ai_indie_games` | `query`, `platform?`, `pricing?`, `year?`, `limit=10` | 258개 검증 AI 인디게임 검색. 플랫폼(Steam/itch.io/Mobile/Roblox/Browser/YouTube)·가격(free/freemium/paid/open_source)·연도 필터. 실측 링크(`url`), AI 활용 유형(`ai_use_types`), 스토어 AI 고지 원문(`ai_disclosure_excerpt`), EN/KO 요약, 태그 반환. |
| `search_game_prompts` | `query`, `category?`, `model?`, `art_style?`, `free_only?`, `limit=10` | 105종 게임 프롬프트 검색. 무료 샘플은 **전체 `prompt_en` + `negative_rules` + `variables`**, 유료는 **2줄 미리보기 + 추천 가격(단건 $2.99~$4.99 · 팩 $12.99~$19.99 · 메가 번들 $39.99) + `Coming soon`**만 반환. 구매 링크 없음. |
| `list_prompt_categories` | `top_category?` | 10 대분류 × 6 소분류 = 60 카테고리 구조, 프롬프트 수, 무료 샘플 ID, 검색 키워드, 한글 설명 반환. |
| `get_build_resources` | `category?`, `query?`, `limit=10` | Build Your Own 64개(에셋 스토어·툴킷·AI 플랫폼·유튜버) 검색. 실측 링크·가격·EN/KO 요약·추천 대상 반환. |

`query`에 `"*"` 또는 빈 문자열을 주면 필터만으로 목록을 볼 수 있습니다.
모든 검색은 **결정론 키워드 매칭**입니다(제목·태그·AI 활용 유형·요약·카테고리명). 모든 단어가 맞는 결과(AND)가 없으면 아무 단어나 맞는 결과로 폴백하고 `loose_match: true`로 알립니다.

### Example calls

```bash
# MCP — tools/call
curl -s -X POST https://ai-game-atlas-mcp.onrender.com/mcp \
  -H 'Content-Type: application/json' -d '{
  "jsonrpc": "2.0", "id": 1, "method": "tools/call",
  "params": {"name": "search_ai_indie_games", "arguments": {"query": "AI companion", "platform": "Steam", "limit": 3}}}'

# 유료 프롬프트 → 2줄 미리보기 + Coming soon (본문 없음)
curl -s -X POST https://ai-game-atlas-mcp.onrender.com/api/search_game_prompts \
  -H 'Content-Type: application/json' -d '{"query": "frost nova", "limit": 3}'

# 무료 샘플만
curl -s "https://ai-game-atlas-mcp.onrender.com/api/search_game_prompts?query=*&free_only=true&limit=50"

# 카테고리 트리
curl -s "https://ai-game-atlas-mcp.onrender.com/api/list_prompt_categories?top_category=vfx"
```

## Endpoints

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/mcp` (또는 `/`) | MCP JSON-RPC 2.0: `initialize`, `notifications/*`(202), `ping`, `tools/list`, `tools/call`, batch. Stateless(세션 ID 없음). |
| GET / DELETE | `/mcp` | 서비스 정보 JSON / 204. |
| OPTIONS | `/mcp` | CORS preflight 204, `Access-Control-Allow-Origin: *`. |
| GET | `/health` | 상태·데이터셋 요약·도구 목록·무료 쿼터. |
| GET | `/llms.txt` | AI 에이전트용 평문 도구 안내. |
| GET | `/.well-known/mcp/server-card.json` | MCP 서버 카드. |
| GET | `/openapi.json` | OpenAPI 3.1.0 — ChatGPT Custom GPT Actions(레거시) 및 OpenAPI 클라이언트용. |
| POST / GET | `/api/{tool}` | 4개 도구의 REST 미러(JSON body 또는 query string). |
| GET | `/` | 사람용 HTML 안내(`?format=json` 또는 `Accept: application/json`이면 JSON). |

## Free plan & errors

- **Free 20 tool calls / client key / UTC day** — client key = `X-Client-Key` 헤더 → `X-Forwarded-For` 첫 IP → 소켓 IP. 초과 시 HTTP **429** + JSON-RPC `-32030` / `data.code: "free_quota_exceeded"` (`resets_at`, `retry_after_seconds`, `Retry-After`). REST는 HTTP 429 + `{"status":"error","error":{"code":"free_quota_exceeded",...}}`.
- 슬라이딩 레이트리밋: `tools/call`·`/api/*` 60회 / 60초 / IP (`-32029` / `"rate_limited"`). `initialize`, `tools/list`, `/health`, `/llms.txt`, `/openapi.json`, server card는 제한 없음.
- `UPGRADE_MODE=off` 고정 — 유료 플랜·결제 링크·가짜 구매 버튼 없음.
- 도구 인자 오류는 프로토콜 오류가 아니라 정상 결과 안의 `status:"error"` + `error{code, message, field?, valid_values?}`로 돌려주고 MCP `isError: true`로 표시합니다.
- 쿼터는 메모리 기반이라 프로세스가 재시작(=Render 절전 후 기동)되면 초기화됩니다. IP·클라이언트 키는 쿼터 계산에만 쓰고 저장하지 않습니다. 개인정보 수집 0.

## Run locally

```bash
cd projects/ai-game-atlas-mcp
python3 scripts/build_data.py                 # 스냅샷 재빌드 (원본 읽기 전용)
python3 -m unittest tests/test_server.py -v   # 75 tests
PORT=8080 python3 server.py                   # http://127.0.0.1:8080
python3 scripts/smoke_test.py --base http://127.0.0.1:8080
python3 server.py --write-static              # llms.txt + server-card.json 스냅샷 갱신
```

## Structure

- `atlas.py` — 데이터 로딩 + 4개 도구 검색 엔진 (stdlib only)
- `server.py` — HTTP/MCP/OpenAPI/llms.txt/server-card 핸들러, 무료 쿼터·레이트리밋
- `data/` — `games.json`(258) · `resources.json`(64) · `prompts.json`(105) · `taxonomy.json`(10×6) · `meta.json`
- `scripts/build_data.py` — 원본 3파일(읽기 전용) → `data/` 스냅샷 빌드
- `scripts/smoke_test.py` — 로컬/라이브 HTTP 스모크 테스트 (`deploy-evidence/` 저장)
- `tests/test_server.py` — 75 tests (데이터·도구·HTTP·REST·쿼터·레이트리밋)
- `examples/` — 4개 도구 request/response JSON 쌍
- `Dockerfile` · `render.yaml` · `requirements.txt`(의존성 0) · `.dockerignore` · `server.json`
- `CONNECT_GPT.md` — ChatGPT·Claude·Cursor·Gemini CLI 연결 30초 가이드
- `DEPLOY_STATUS.md` · `deploy-evidence/` · `deploy-screenshots/` — 라이브 배포 검증 기록

## Honest limits

- 유료 프롬프트 95종은 **미리보기 2줄과 가격만** 제공합니다(본문·negative rules·variables 미포함). 체크아웃은 아직 `Coming soon`이며 이 서버에는 구매 링크가 없습니다.
- 게임 28개는 스토어 AI 고지 원문이 수집되지 않아 `ai_disclosure_excerpt: null`, `disclosure_captured: false`로 표시합니다 — AI 사용을 숨겼다는 뜻이 아닙니다.
- 검색 순위는 결정론 키워드 점수이며 LLM 판단이 아닙니다.
- Render Free 절전 후 첫 호출은 최대 ~50초 걸릴 수 있습니다.

## Links

- PlayForge (예정 사이트): https://imloveleejoy-code.github.io/playforge/
- GitHub: https://github.com/imloveleejoy-code/ai-game-atlas-mcp
- MCPlix Tool Hub: https://imloveleejoy-code.github.io/joyleestudio-tools/
