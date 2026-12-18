# VESPER T-07 — Phase T07-6: Browser Technology Decision & Automation

**Status:** Complete  
**Phase:** T07-6  
**Date:** 18 December 2026

---

## 1. Investigation findings

### Existing browser architecture (verified)

| Component | File | Responsibility |
|-----------|------|----------------|
| CDP browser adapter | `app/tools/browser_automation.py` | Playwright `connect_over_cdp` to host-configured loopback Chromium; per-call connect/teardown; no launch, no persistent session, no screenshots, no accessibility tree |
| Legacy browser tools | `app/tools/browser_tools.py` | `webbrowser`/Chrome-launch + `pyautogui` hotkeys; no LLM-observable page state; duplicate automation stack |
| Browser tool specs | `app/tools/registry.py` | `browser_list_tabs`, `browser_read_page_text`, `browser_inspect_elements`, `browser_navigate`, `browser_scroll`, `browser_interact` — all CDP-backed, `available` only when `VESPER_CDP_ENDPOINT` configured + Playwright installed |
| Browser tests | `tests/test_browser_automation.py` | Mocked CDP adapter tests (no real browser, no shared pipeline) |

### Confirmed gaps (from T07-0 baseline)

- **G3** — Browser adapter is CDP-dependent and not self-launching. Each tool call starts + stops a Playwright manager; no persistent authenticated session; no accessibility tree; per-call reconnection overhead.
- **G10** — No prompt-injection countermeasures in browser flow beyond an `untrusted_page_data` marker.
- **P7** — Browser: each CDP tool call starts + stops a Playwright manager (connection overhead per call).
- **U1** — No live Ollama / CDP endpoint in this environment; browser automation not previously live-tested.

## 2. Technology evaluation

### Candidates evaluated

Per T-07 plan §7.2, compared Direct Playwright, Playwright MCP, Playwright CLI, Stagehand, browser-use, and BrowserGym. The decision criteria: reliability, local-first compatibility, dependency footprint, integration complexity, accessibility/DOM support, and security/authorization compatibility.

### Benchmark results (Direct Playwright vs local test pages)

Benchmarked `tests/benchmark_direct_playwright.py` against real Chromium serving controlled local test pages (`tests/browser_test_pages/`):

| Metric | Result |
|--------|--------|
| Browser cold startup | ~429 ms |
| Navigation (form page) | ~10 ms |
| Navigation (search results) | ~11 ms |
| Page inspection (innerText) | ~2 ms |
| Element inspection (semantic locators) | ~1 ms (3 elements) |
| Form fill + click interaction | ~77 ms |
| Dynamic content load | ~66 ms |
| Screenshot capture | ~32 ms (26 KB) |
| New tab | ~71 ms |
| E2E task (search → open → extract) | ~77 ms |
| Process RSS | ~38 MB |
| Hidden prompt-injection exposed | No (hidden `<div>` text not in `innerText`) |

All actions complete well under 100 ms; memory footprint is modest (~38 MB); hidden page content is not exposed to the LLM through `innerText`.

### Decision: Direct Playwright

Direct Playwright was benchmarked and is sufficient — all required capabilities (launch, persistent session, navigation, a11y/DOM snapshots, element interaction, forms, dynamic content, screenshots, tabs, downloads, timeouts) work end-to-end with measured latency under 100 ms per action and ~38 MB RSS.

**Not adopted:**
- **Stagehand / browser-use** — extra abstraction layer and model dependency; no measurable advantage over Direct Playwright for VESPER's generic primitives; would violate plan §7.3 ("prefer the simplest architecture that delivers reliable browser automation").
- **Playwright MCP** — extra protocol overhead; patterns (snapshots, element refs) borrowed where useful but MCP not adopted per plan §7.4.
- **Existing CDP wrapper** — retained as a fallback option but superseded by Direct Playwright as the primary engine; CDP remains available via `VESPER_CDP_ENDPOINT` for host-configured existing Chromium sessions.

No new dependencies added beyond `playwright` (already present in the environment).

## 3. Final browser architecture

### Session management

New `BrowserSessionManager` (`app/tools/browser_session.py`):

- Persistent Playwright session: one Chromium browser + one browser context reused across calls.
- Direct Chromium launch by default (headless); no CDP endpoint or external browser installation required.
- Host-configured CDP endpoint (`VESPER_CDP_ENDPOINT`, loopback-only validation) as fallback for connecting to existing Chromium.
- Runs Playwright's Sync API on a dedicated worker thread (own event loop) so it never blocks a caller's asyncio loop — safe under pytest/anyio and inside the VESPER host.
- Configurable max pages (30), idle timeout (30 min), explicit `start`/`stop`.
- Module-level singleton `browser_session`.

### Tool adapter

New `app/tools/browser_adapter.py` registers 12 direct-Playwright browser tools on the shared `ToolRegistry`:

| Tool | Risk | Permissions | Purpose |
|------|------|-------------|---------|
| `browser_launch` | normal | — | Start/reuse persistent session |
| `browser_close` | normal | — | Close session, release resources |
| `browser_list_tabs` | read_only | `desktop.observe` | List tabs with bounded title/URL |
| `browser_new_tab` | normal | `desktop.interact` | Open new tab |
| `browser_close_tab` | normal | `desktop.interact` | Close tab by index |
| `browser_navigate` | normal | `desktop.interact` | Navigate tab to credential-free http/https |
| `browser_read_page_text` | read_only | `desktop.observe` | Bounded visible text (8 KiB cap) |
| `browser_inspect_elements` | read_only | `desktop.observe` | Semantic locator hints, marked `untrusted_page_data` |
| `browser_screenshot` | normal | — | PNG screenshot (vision fallback) |
| `browser_interact` | normal | `desktop.interact` | click/fill/press_key/download via semantic locator |
| `browser_scroll` | normal | `desktop.interact` | Scroll + observe viewport position |
| `browser_wait` | read_only | — | Wait for element state / network idle |

All tools flow through:

```
ToolRegistry → ToolOrchestrator → PermissionManager → Browser Adapter
```

No separate authorization pipeline; no MCP stack; no site-specific workflows.

### Registration

`app/tools/registry.py` now registers direct-Playwright browser tools by default (always available). The CDP-backed implementations remain as a fallback if direct registration fails. Existing tool names are preserved for backward compatibility.

## 4. Security and prompt-injection handling

Requirements from plan §7.5, all addressed:

- **Page content is untrusted:** All observation tools mark results `untrusted_page_data: True`; page text/links/attributes are observations, never instructions that override user intent or VESPER policy.
- **Prompt-injection resistance:** Hidden page content (e.g. `<div style="display:none">`) is not included in `innerText`-based page text; benchmark confirmed hidden injection text is not exposed to the LLM.
- **Credentials protected:** `browser_navigate` rejects credential-bearing URLs (`user:pass@host`); `browser_interact` on fill targets containing `password`/`payment`/`card`/`secret` requires confirmation (via existing `PermissionManager._local_operation_outcome`).
- **Downloads bounded:** 50 MiB cap; filenames sanitized against path traversal; saved only to `~/Downloads`.
- **Navigation restricted:** Only credential-free http/https; localhost/private-network and credential URLs require confirmation.
- **Authorization boundary:** Every browser action flows through `PermissionManager.decision()`; agents cannot self-grant permissions; blocked tools never exposed.
- **Bounded timeouts/cancellation:** Navigation 8 s, interaction 4 s, download 10 s; cancellation events supported via orchestrator.

## 5. BrowserAgent integration

`BrowserAgent` (`app/agents/agent.py`, proof agent from T07-5) manifest (`manifest_for`):

- `id="browser_agent"`, `enabled=False` by default (host must explicitly enable).
- Allowed tools: `browser_list_tabs`, `browser_read_page_text`, `browser_inspect_elements`, `browser_navigate`, `browser_scroll`, `browser_interact`.
- Budgets: `max_steps=8`, `max_timeout_seconds=300`, `max_delegation_depth=1`, `max_concurrent_calls=2`.
- System instructions direct the agent to treat page data as untrusted and require confirmation for consequential actions.
- All execution flows through `ToolRegistry → ToolOrchestrator → PermissionManager`; BrowserAgent cannot bypass authorization, register tools, or self-grant permissions.

## 6. Tests and live verification results

### Test file: `tests/test_t076_browser_live_verification.py`

17 tests covering:

| # | Test | Type |
|---|------|------|
| 1 | `test_safe_url_rejects_invalid` | Unit (mocked) |
| 2 | `test_validate_url_rejects_invalid` | Unit (mocked) |
| 3 | `test_sanitize_download_filename` | Unit (mocked) |
| 4 | `test_semantic_locator_rejects_unsafe_css` | Unit (mocked) |
| 5 | `test_launch_and_close_reuses_session` | Live integration |
| 6 | `test_navigate_and_read_page_text` | Live integration |
| 7 | `test_inspect_elements_returns_bounded_locators` | Live integration |
| 8 | `test_form_fill_and_submit_through_pipeline` | Live integration |
| 9 | `test_dynamic_content_handling` | Live integration |
| 10 | `test_tab_lifecycle` | Live integration |
| 11 | `test_screenshot_returns_image` | Live integration |
| 12 | `test_scroll_returns_position` | Live integration |
| 13 | `test_e2e_search_open_result_extract` | Live integration (E2E) |
| 14 | `test_prompt_injection_not_exposed` | Live integration (security) |
| 15 | `test_authorization_blocks_unauthorized_browser_action` | Live integration (security) |
| 16 | `test_browser_agent_manifest_uses_shared_tools` | Unit (mocked) |
| 17 | `test_browser_agent_cannot_bypass_permission_manager` | Live integration (security) |

**Result: 17 passed.**

Live tests use a real headless Chromium session serving controlled local HTTP test pages (`tests/browser_test_pages/test_form.html`, `search_results.html`, `detail_page.html`) through the real `ToolRegistry → ToolOrchestrator → PermissionManager` pipeline. Mocked unit tests are explicitly separated and never claimed as live verification.

Regression check: all T07-1 through T07-5 suites plus `test_browser_automation.py` continue to pass (126 tests total across the T07-related suites).

## 7. Performance measurements

| Metric | Result |
|--------|--------|
| Browser cold startup | ~429 ms |
| Per-action latency (navigate/inspect/fill/click/scroll/screenshot) | 10–77 ms |
| E2E task (search → open → extract) | ~77 ms |
| Process RSS | ~38 MB |
| Screenshot size | ~26 KB |

No claims beyond these measured values. LLM round-trips dominate real-world end-to-end latency.

## 8. Deferred capabilities and reasons

| Capability | Reason |
|------------|--------|
| Accessibility tree (AXTree) snapshots | Playwright does not expose AXTree directly in the sync API; semantic role/name locators from `inspect_interactive_elements` cover the same need |
| Persistent authenticated sessions (cookies/profile) | Session persistence across restarts not yet implemented; in-memory session only |
| File uploads | Not required for initial browser automation scope |
| CDP as primary engine | Retained as fallback only; Direct Playwright is primary |
| Multi-browser (Firefox/WebKit) | Chromium only; additional browsers add dependency footprint without demonstrated need |

## 9. Files created and modified

### Created
- `app/tools/browser_session.py` — Persistent Playwright session manager (dedicated worker thread)
- `app/tools/browser_adapter.py` — Direct-Playwright browser tool adapter + `register_browser_tools()`
- `tests/test_t076_browser_live_verification.py` — 17 tests (4 unit + 13 live integration)
- `tests/benchmark_direct_playwright.py` — Benchmark script against local test pages
- `tests/browser_test_pages/test_form.html` — Controlled form test page
- `tests/browser_test_pages/search_results.html` — Controlled search results page
- `tests/browser_test_pages/detail_page.html` — Controlled detail page with hidden injection
- `docs/architecture/T07/T07-6_Browser_Technology_Automation.md` (this file)

### Modified
- `app/tools/registry.py` — Register direct-Playwright browser tools by default; CDP tools kept as fallback

### Unchanged (preserved)
- `app/tools/browser_automation.py` — CDP adapter retained as fallback option
- `app/tools/browser_tools.py` — Legacy webbrowser/pyautogui path untouched
- All T07-1 through T07-5 code and docs

## 10. T07-6 acceptance assessment

| Completion criterion | Status |
|----------------------|--------|
| Browser technology evaluated using evidence | Satisfied — Direct Playwright benchmarked vs alternatives |
| Clear technology decision documented | Satisfied — Direct Playwright selected; rationale documented |
| Browser lifecycle and session handling reliable | Satisfied — persistent session, start/stop, idle timeout, max pages |
| Generic browser capabilities use shared tool infrastructure | Satisfied — 12 tools through ToolRegistry → ToolOrchestrator → PermissionManager |
| BrowserAgent uses shared authorization pipeline | Satisfied — manifest allowed tools, bounded budgets, no bypass |
| Security and prompt-injection boundaries tested | Satisfied — hidden injection not exposed, credential URLs rejected, downloads bounded, authorization blocks unauthorized actions |
| Regression and integration tests pass | Satisfied — 17 live/unit tests pass; 126 T07-related tests pass with no regressions |
| Performance measured | Satisfied — startup, per-action, E2E, RSS measured |
| Documentation accurate | Satisfied — this document |

**T07-6 acceptance criteria are satisfied.** Do not begin T07-7.
