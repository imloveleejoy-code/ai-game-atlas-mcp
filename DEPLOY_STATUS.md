# DEPLOY_STATUS.md — PlayForge · AI Game Atlas MCP 라이브 배포 완료 (2026-12-24 HST)

`projects/ai-game-atlas-mcp/`(신규 전용 폴더)에 **ChatGPT · Claude · Cursor · Gemini CLI용 무료 Stateless Streamable-HTTP MCP 서버**를 구축하고, GitHub 공개 저장소 업로드 → Render Free(Docker, `$0/month`) 라이브 배포 → 실서버 스모크 검증까지 마쳤다.

- 전 과정 **$0 지출**: Render Free($0/month, 0.1 CPU, 512 MB, 카드 등록 없음), 유료 플랜·도메인·광고 없음.
- `UPGRADE_MODE=off` 고정 — 결제 링크·유료 플랜·체크아웃 버튼·가짜 구매 URL 없음.
- 무료 **20 tool calls/day per client key (UTC)**, no auth, no API key, 개인정보 0.
- **원본 폴더 무수정**: `projects/ai-game-atlas/`·`projects/ai-game-atlas-research/`는 읽기만 했다(해시·파일 변경 0). 모든 산출물은 `projects/ai-game-atlas-mcp/` 안에만 있다.
- **브랜드**: 조이 최종 확정 **`PlayForge`**(2026-12-24, `#16972`). 표시 브랜드명과 예정 사이트 `https://imloveleejoy-code.github.io/playforge/`를 `server.py`(카드·llms.txt·OpenAPI·HTML), `server.json`, `server-card.json`, `llms.txt`, `CONNECT_GPT.md`, `README.md`에 반영했다. 기술 서비스명 `ai-game-atlas`, 저장소/호스트 `ai-game-atlas-mcp`는 브리프대로 유지.

## 1. 구현 (`projects/ai-game-atlas-mcp/`)

- `scripts/build_data.py` — 원본 3파일(읽기 전용) → `data/` 스냅샷 빌드
  - `data/games.json` **258** (Steam 148 · itch.io 63 · Browser 20 · Mobile 12 · Roblox 10 · YouTube 5; AI 고지 원문 230개 포함, 28개는 `disclosure_captured:false`)
  - `data/resources.json` **64** (AI game platforms 14 · dev toolkits & hubs 16 · asset stores & packs 18 · YouTube creators 16)
  - `data/prompts.json` **105** — `free_sample:true` 10종은 전체 `prompt_en` + `negative_rules` + `variables`; 유료 95종은 **2줄 미리보기(≤240자) + 가격 + `Coming soon`**만. **유료 본문·negative rules·variables는 스냅샷에도 포함되지 않음** (빌드 스크립트가 누출 시 실패).
  - `data/taxonomy.json` **10 대분류 × 6 소분류 = 60**
- `atlas.py` — 4개 도구의 결정론 검색 엔진 (stdlib only, LLM 0, 네트워크 0)
  1. `search_ai_indie_games(query, platform?, pricing?, year?, limit=10)`
  2. `search_game_prompts(query, category?, model?, art_style?, free_only?, limit=10)`
  3. `list_prompt_categories(top_category?)`
  4. `get_build_resources(category?, query?, limit=10)`
- `server.py` — Stateless Streamable-HTTP MCP + REST mirror
  - `POST /mcp`(또는 `/`): JSON-RPC 2.0 `initialize` / `notifications/*`(202) / `ping` / `tools/list` / `tools/call` / batch. 세션 ID 없음.
  - `GET /health`, `/llms.txt`, `/.well-known/mcp/server-card.json`, **`/openapi.json` (OpenAPI 3.1.0)**, `/robots.txt`, `/`(HTML, `?format=json`), `GET /mcp`(정보), `DELETE /mcp`(204), `OPTIONS`(204 CORS `*`)
  - `POST|GET /api/{tool}` — 4개 도구 REST 미러 (Custom GPT Actions·OpenAPI 클라이언트용)
  - 무료 쿼터 UTC 하루 20회/클라이언트 키(`X-Client-Key` → `X-Forwarded-For` 첫 IP → 소켓 IP), 초과 시 HTTP 429 + JSON-RPC `-32030`/`free_quota_exceeded`(`resets_at`·`retry_after_seconds`·`Retry-After`), 슬라이딩 레이트리밋 60회/60초(`-32029`), body 1 MiB(413). 응답 헤더 `X-Free-Quota-Limit/Remaining/Used/Reset`·`MCP-Protocol-Version`.
  - 프로토콜 버전 2024-11-05 / 2025-03-26 / 2025-06-18 / 2025-11-25 에코.
- `tests/test_server.py` — **75 tests** (데이터·도구·필터·오류·HTTP·REST·쿼터·레이트리밋·OpenAPI·PlayForge 브랜드)
- `scripts/smoke_test.py` — 로컬/라이브 22-check 스모크 (헤더 대소문자 무시, Render 프록시 대응)
- `examples/` 10개(5쌍), `Dockerfile`, `render.yaml`, `requirements.txt`(의존성 0), `.dockerignore`, `server.json`, `llms.txt`, `server-card.json`, `README.md`, `CONNECT_GPT.md`

## 2. 로컬 검증 결과

- `python3 -m unittest tests/test_server.py -v` → **Ran 75 tests — OK** (3.1s) — `test-results.txt`
- 로컬 HTTP 스모크 `python3 scripts/smoke_test.py --base http://127.0.0.1:18080` → **22/22 PASS**
- `validate_startup()`: 게임 258 · 리소스 64 · 프롬프트 105 · 무료 10 · 카테고리 10×6 · 유료 본문 누출 0
- 검증 항목: 무료 샘플은 `prompt_en`+`negative_rules`+`variables` 반환, 유료는 `preview_lines` 2줄(≤240자)·`price`·`status:"Coming soon"`만 반환하고 `prompt_en`/`negative_rules`/`variables`/`purchase_url` 없음 / 플랫폼 6종·가격 4종·연도·부분일치 `loose_match` / 카테고리 top·sub·dataset 별칭 / 모델·아트스타일·free_only 필터 / 결정론(같은 입력 → 바이트 동일) / 잘못된 인자 `status:"error"`+`valid_values` / 404·413·-32700·-32600·-32601·-32602 / CORS `*` / 쿼터 20회 후 429 / 레이트리밋 429 / `UPGRADE_MODE=off` 고정.

## 3. GitHub 공개 저장소 (생성·업로드 완료)

- **URL**: https://github.com/imloveleejoy-code/ai-game-atlas-mcp — **Public** (`private:false`, `visibility:public`, branch `main`)
- **30 files, 17 commits**, HEAD `5478114` (deployed commit **`c65fb16`** — 차이는 배포 후 `scripts/smoke_test.py` 1파일뿐, 런타임 이미지와 무관)
- 업로드는 `gh` 토큰 무효라 브라우저 GitHub 세션(`imloveleejoy-code`) 웹 UI로 처리. GitHub Contents API(`ref=HEAD`)로 전 파일 sha256 로컬과 **일치** 확인(`.dockerignore` 포함).
- 주요 커밋: `Add ai-game-atlas-mcp v1.0…`(루트 12파일) → data(5) → tests → examples(10) → scripts(2) → `.dockerignore` → `Brand: PlayForge — AI Game Atlas MCP`(server.py·llms.txt·server-card.json·server.json·README·CONNECT_GPT) → `Tests: assert PlayForge…` → `smoke_test: case-insensitive headers…` → HEAD `5478114`.
- 비로그인 raw CDN은 직후 구버전 캐시를 잠시 반환했으나(이전 배포들과 동일), Contents API `ref=HEAD`와 공개 페이지 README에서 최신 내용 확인.

## 4. Render Free 라이브 배포 (실제 배포·검증 완료)

- **라이브 URL**: https://ai-game-atlas-mcp.onrender.com
  - MCP `https://ai-game-atlas-mcp.onrender.com/mcp`
  - OpenAPI `…/openapi.json` · Health `…/health` · Agent guide `…/llms.txt` · Server card `…/.well-known/mcp/server-card.json`
- **Service ID** `srv-dcmvotavcj2c73c22f9g` / **Deploy ID** `dep-dcmvotivcj2c73c22ga0` / First Deploy, 소스 `c65fb16`, 빌드 **23.5s**, 상태 **Live** (2026-12-25 00:17:42 EST = 05:17:42 UTC 생성 → 첫 `/health` 200 05:18:06 UTC)
- 설정: Docker · **Free ($0/month, 0.1 CPU, 512 MB)** · Oregon (US West) · branch `main` · Dockerfile `./Dockerfile` · Build Context `.` · Health Check Path `/health` · 자동 배포 비활성(Public Git Repository 경로 → Manual Deploy)
- 환경변수 4개: `FREE_CALLS_PER_DAY=20`, `RATE_LIMIT_ENABLED=true`, `RATE_LIMIT_MAX_CALLS=60`, `RATE_LIMIT_WINDOW_SECONDS=60`
  → 라이브 `/health`: `free_calls_per_day:20`, `upgrade_mode:"off"`, `paid_plans:false`, `checkout_links:false`, `rate_limit_enabled:true`, `rate_limit_max_calls:60`, `auth:"none"`, `cors:true`
- Render 대시보드상 Oregon에 기존 서비스 10개 + 신규 1개(`ai-game-atlas-mcp`). 기존 서비스는 손대지 않았다.

## 5. 라이브 스모크 결과 (2026-12-25 05:18 UTC, 원본 `projects/ai-game-atlas-mcp/deploy-evidence/`)

`python3 scripts/smoke_test.py --base https://ai-game-atlas-mcp.onrender.com --out deploy-evidence` → **22/22 PASS**

| 요청 | HTTP | 결과 |
|---|---|---|
| `GET /health` | 200 | `status:"ok"`, service `ai-game-atlas` 1.0.0, tools 4, dataset games 258·resources 64·prompts 105(free 10·paid 95)·categories 10/60, `free_calls_per_day:20`, `upgrade_mode:"off"`, `paid_plans:false`, `checkout_links:false`, CORS `*` |
| `GET /llms.txt` | 200 | 8,266 B, `# PlayForge — AI Game Atlas MCP (ai-game-atlas)`, PlayForge 사이트 링크 포함 |
| `GET /.well-known/mcp/server-card.json` | 200 | `name:"ai-game-atlas"`, **`brand:"PlayForge"`**, `title:"PlayForge — AI Game Atlas MCP"`, tools 4, `links.website = https://imloveleejoy-code.github.io/playforge/` |
| `GET /openapi.json` | 200 | OpenAPI **3.1.0**, paths 4, info.title `PlayForge — AI Game Atlas MCP — REST Actions`, `externalDocs` = PlayForge 예정 사이트 |
| `GET /` (HTML) | 200 | 3,762 B, PlayForge — AI Game Atlas MCP 안내 |
| `OPTIONS /mcp` | 204 | `Access-Control-Allow-Origin: *`, Allow-Methods `GET, POST, OPTIONS, DELETE` |
| `POST /mcp` initialize | 200 | `serverInfo {ai-game-atlas, 1.0.0}`, `protocolVersion 2025-03-26`, `MCP-Protocol-Version: 2025-03-26` |
| `notifications/initialized` | 202 | 빈 본문 |
| `tools/list` | 200 | `search_ai_indie_games, search_game_prompts, list_prompt_categories, get_build_resources` (annotations readOnly/idempotent, outputSchema 포함) |
| `search_ai_indie_games` ("AI companion", Steam, 3) | 200 | `status:"ok"`, returned 3 / total 7, 첫 결과 스팀 실측 링크 + AI 고지 원문 — 로컬과 **바이트 동일** |
| `search_game_prompts` ("frost nova", 3) | 200 | VFX-003 `status:"Coming soon"`, `preview_lines` 2줄, `price.single_usd 3.99`·팩 14.99·번들 39.99, **`prompt_en`/`negative_rules` 없음** — 로컬과 바이트 동일 |
| `list_prompt_categories` (vfx) | 200 | vfx 1개 대분류, 6 소분류 (prompt_count 12, free 2) — 로컬과 바이트 동일 |
| `get_build_resources` (creators, 3) | 200 | returned 3 / total 16 — 로컬과 바이트 동일 |
| 잘못된 인자 tools/call | 200 | `isError:true`, `error.code:"invalid_category"` |
| `POST /api/*` 4종 + `GET /api/list_prompt_categories?top_category=vfx` | 200 | 모두 `status:"ok"` |
| `/api/search_ai_indie_games` 잘못된 platform | 400 | `error.code:"invalid_platform"` |
| `/nope` / `DELETE /mcp` | 404 / 204 | — |
| 도구 호출 응답 헤더 | — | `X-Free-Quota-Limit: 20`, `X-Free-Quota-Remaining` 감소, `X-Free-Quota-Reset: 2026-12-26T00:00:00Z` |

**라이브 무료 쿼터 실측** (`deploy-evidence/quota-429.json`): 별도 `X-Client-Key`로 21회 호출 → 1~20회 200(remaining 19→0), **21회째 429** + `Retry-After: 67284` + `{"error":{"code":"free_quota_exceeded","limit":20,"used":20,"remaining":0,"resets_at":"2026-12-26T00:00:00Z",...}}`.

스크린샷: `deploy-screenshots/` — 배포 폼($0/month Free, /health), Render Live(Service ID·Live·23.5s), Environment 4키, Settings(Oregon·main·Dockerfile), GitHub Public repo.

## 6. 남은 것 / 참고

- **공식 OpenAI 디렉터리 공개 심사**: 미제출. 게시하려면 OpenAI Platform Dashboard에서 **1회 신분증(individual) 또는 사업자(business) 인증** + 플러그인 ZIP·테스트 케이스 5+3·시연 영상·도메인 챌린지(`/.well-known/openai-apps-challenge`) 호스팅이 필요하다. 개인용 연결(Plugins 커스텀 MCP 서버)은 인증 불필요, 대신 ChatGPT **Plus/Pro/Business/Enterprise/Edu** 플랜이 필요(Free 플랜은 Developer mode 없음). Custom GPT Actions는 2026-12-11 은퇴 절차 진행 중이라 레거시 경로로만 안내.
- **공식 MCP Registry(`server.json`)** 게시는 미실행(`mcp-publisher` 로그인은 사용자 승인 필요). `server.json`은 `io.github.imloveleejoy-code/ai-game-atlas`, remote `https://ai-game-atlas-mcp.onrender.com/mcp`로 준비됨.
- **PlayForge 사이트**(`https://imloveleejoy-code.github.io/playforge/`)는 아직 예정 단계 — 링크는 "planned site / 예정 사이트"로만 표기했다.
- **자동 배포**: Public Git Repository 경로라 Manual Deploy만 가능. 소스 변경 시 Render 대시보드 → Manual Deploy. Render Free는 15분 무트래픽 시 절전(첫 응답 ~50초), 쿼터는 메모리 기반이라 재시작 시 초기화.
- 이 배포로 변경된 다른 폴더: 없음. 별도로 눈에 띈 것: 없음.
