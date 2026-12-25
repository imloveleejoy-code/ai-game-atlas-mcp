# ChatGPT · Claude · Cursor · Gemini CLI에 PlayForge — AI Game Atlas MCP 연결하기 (30초 가이드)

> 브랜드: **PlayForge** (예정 사이트: https://imloveleejoy-code.github.io/playforge/) · 기술 서비스명/저장소/호스트는 `ai-game-atlas-mcp` 그대로.

라이브 주소 (2026-12-24 배포):

- **MCP URL (Streamable HTTP)**: `https://ai-game-atlas-mcp.onrender.com/mcp`
- **OpenAPI 3.1 URL**: `https://ai-game-atlas-mcp.onrender.com/openapi.json`
- **Health**: `https://ai-game-atlas-mcp.onrender.com/health` · **Agent guide**: `https://ai-game-atlas-mcp.onrender.com/llms.txt`
- 인증 없음(`No Auth`) · 무료 20 calls/day per client key (UTC) · 개인정보 0 · 구매 링크 0.

> 2026-12 기준 ChatGPT는 **Plugins(플러그인)** 안에서 커스텀 MCP 서버를 연결합니다(예전 이름 Connectors). **Custom GPT Actions는 2026-12-11 은퇴 절차**가 진행되어 기존 GPT에서만 쓸 수 있습니다 — 그래서 아래 ①이 주 경로이고, ②는 레거시 경로입니다.

---

## ① ChatGPT (주 경로 — Plugins에 커스텀 MCP 서버 추가)

**준비**: ChatGPT **Plus / Pro / Business / Enterprise / Edu** 플랜의 웹 앱이 필요합니다. **Free 플랜에는 Developer mode가 없습니다.** Business/Enterprise는 관리자가 먼저 허용해야 합니다.

1. ChatGPT 오른쪽 위 프로필 → **Settings → Security and login → Developer mode 켜기** (경고 확인).
   - 메뉴가 이미 **Plugins** 페이지의 **＋ → Create MCP App**으로 보이면 Developer mode가 이미 켜진 것입니다. 바로 2번으로.
2. **Plugins** 페이지 → **＋ (Add)** → **Add custom MCP server** (또는 **Create MCP App**).
   - Name: `PlayForge` (`PlayForge — AI Game Atlas` 가능)
   - Description(선택): `AI indie games + game prompts (free)`
   - Connection: **Server URL** → `https://ai-game-atlas-mcp.onrender.com/mcp`
   - Authentication: **No Auth**
   - 위험 안내 확인 체크 → **Create** → 도구 4개(`search_ai_indie_games`, `search_game_prompts`, `list_prompt_categories`, `get_build_resources`)가 보이면 완료.
3. 새 대화에서 입력창 **＋ → Developer mode** (또는 Plugins) → **AI Game Atlas** 선택 → 질문하기.
   - 예: “AI 컴패니언 게임 중 스팀에 있는 거 3개 찾아줘”
   - 예: “프로스트 노바 VFX 프롬프트 무료 샘플 보여줘”
   - 예: “VFX 카테고리 구성 보여줘”

## ② ChatGPT Custom GPT Actions (레거시 — 은퇴 전 기존 GPT에서만)

기존 Custom GPT를 편집할 수 있는 계정이라면:

1. GPT 편집 화면 → **Configure → Actions → Create new action**
2. **Authentication: None** → Schema → **Import from URL** → `https://ai-game-atlas-mcp.onrender.com/openapi.json` → **Create**
3. GPT Instructions에 붙여넣기:

```
Use the PlayForge (AI Game Atlas) action for any question about AI-made indie games, AI game disclosure, game-development prompts (VFX, characters, items, world, UI, 3D, code, design, audio, marketing art), prompt categories, or game-dev tools/assets/YouTube creators. Call the matching operation instead of answering from memory. Paid prompts only show a 2-line preview and "Coming soon" — never claim they can be purchased.
```

> 새 GPT를 만들 수 없는 계정이면 ①(Plugins)을 쓰세요. Actions가 막혀도 이 서버의 `/openapi.json`과 `/api/*`는 그대로 살아 있습니다.

---

## ③ Claude (Claude 앱 · Claude Code)

**Claude 앱(웹/데스크톱, Pro/Max/Team/Enterprise)**
1. Settings → **Connectors** → **Add custom connector**
2. Name `AI Game Atlas` · URL `https://ai-game-atlas-mcp.onrender.com/mcp` (인증 없음) → Add
3. 대화에서 Connector를 켜고 질문.

**Claude Code (터미널)**

```bash
claude mcp add --transport http ai-game-atlas https://ai-game-atlas-mcp.onrender.com/mcp
# 확인
claude mcp list
```

## ④ Cursor

`~/.cursor/mcp.json` (또는 프로젝트 `.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "ai-game-atlas": {
      "url": "https://ai-game-atlas-mcp.onrender.com/mcp"
    }
  }
}
```

Cursor → Settings → MCP에서 `ai-game-atlas`(PlayForge)가 초록불이면 완료.

## ⑤ Gemini CLI

```bash
gemini mcp add --transport http --scope user ai-game-atlas https://ai-game-atlas-mcp.onrender.com/mcp
```

또는 `~/.gemini/settings.json`에 직접:

```json
{
  "mcpServers": {
    "ai-game-atlas": {
      "httpUrl": "https://ai-game-atlas-mcp.onrender.com/mcp"
    }
  }
}
```

(`httpUrl` = Streamable HTTP, `url` = 레거시 SSE — 꼭 `httpUrl`을 쓰세요.) 세션 안에서 `/mcp`로 `CONNECTED` 확인.

---

## 참고 링크

- PlayForge 사이트(예정): https://imloveleejoy-code.github.io/playforge/
- 서버 안내: https://ai-game-atlas-mcp.onrender.com/llms.txt · https://ai-game-atlas-mcp.onrender.com/openapi.json

## 연결 확인용 질문 4개

- “AI로 만든 Roblox 게임 찾아줘” → `search_ai_indie_games(platform="Roblox")`
- “무료로 볼 수 있는 게임 프롬프트 샘플 뭐 있어?” → `search_game_prompts(free_only=true)`
- “오디오 프롬프트 카테고리 6개 보여줘” → `list_prompt_categories(top_category="audio")`
- “게임 개발 유튜버 추천해줘” → `get_build_resources(category="creators")`

## 무료 쿼터·에러

- **20 tool calls / client key / UTC day** (헤더 `X-Client-Key`가 있으면 그 값, 없으면 IP). 초과 시 HTTP 429 + `free_quota_exceeded`(`resets_at`, `retry_after_seconds`).
- 도구 인자 오류는 `status:"error"` + `error.code`(예: `invalid_platform`, `invalid_category`)로 돌아옵니다.
- Render Free가 15분 유휴 후 절전되면 첫 호출이 ~50초 걸릴 수 있습니다(이후 빠름).

## 공식 OpenAI 디렉터리(플러그인/앱) 공개 심사 — 1회 신분증 인증 필요 여부

- **개인적으로 ChatGPT에 붙여 쓰는 ①·② 경로는 신분증 인증이 필요 없습니다.** (플랜 요건만 충족하면 됨)
- **OpenAI 공개 디렉터리에 게시(플러그인 제출)** 하려면 OpenAI Platform Dashboard에서 **1회 신분증/사업자 인증**이 필요합니다:
  - 본인 이름으로 게시 → **individual verification**, 사업자명으로 게시 → **business verification**. 인증 없이 제출하면 리뷰에서 거부됩니다.
  - 그 외: 플러그인 ZIP 제출, 자동 점검, 테스트 케이스 5개(긍정) + 3개(부정), 시연 영상, 도메인 소유 확인(`https://ai-game-atlas-mcp.onrender.com/.well-known/openai-apps-challenge`에 챌린지 토큰 호스팅 — 제출 시점에 OpenAI가 토큰 발급), 개인정보처리방침 URL.
- 이 서버는 아직 공개 디렉터리에 제출하지 않았습니다(추가 비용 $0, 계정 클레임 가능).

참고: OpenAI Help Center “Configuring actions in GPTs”(Custom GPT 은퇴 안내), “Connecting custom MCP servers in ChatGPT”, OpenAI Developers “Submit plugins / Remote MCP server review requirements”(individual/business verification).
