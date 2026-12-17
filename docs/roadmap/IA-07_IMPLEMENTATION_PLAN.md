# IA-07 Implementation Plan — Universal Computer Interaction

## Existing capabilities

- `app/tools/screen_tools.py` captures a screen or region using `mss`, `pyautogui`, or a Windows PowerShell/GDI fallback. It reports the active window and can save images. `read_screen` runs Tesseract or RapidOCR only when an image path is supplied. It does not expose a UI tree, locate controls, or verify an interaction.
- `app/tools/system_tools.py` reads the foreground window title and launches discovered applications. `app/environment/discovery.py` inventories visible window titles, not controls. `app/tools/app_discovery.py` already provides dynamic Windows application discovery and should remain the source for application identity.
- `app/tools/writing_tools.py` uses clipboard plus `pyautogui` for typing/pasting. `app/tools/browser_tools.py` includes keyboard shortcuts for tabs, focus and scrolling; these are not semantic browser automation or general mouse/control interaction.
- `app/tools/registry.py` registers these functions as tools. `app/tools/base.py`, `permissions.py`, and `orchestrator.py` provide the existing `ToolSpec`, registry, host-granted permission scopes, risk/confirmation policy, bounded payloads, cooperative cancellation, normalized results and events. Keep this as the sole dispatch path.
- IA-05 reuses `ApplicationRegistry`, bounded environment snapshots and task-relevant context assembly. IA-06 documents that desktop/UI automation is deferred to IA-07. Existing tests cover the central tool policy and execution behavior; `tests/test_desktop_ui.py` covers VESPER’s own UI, not controlling other applications.

## Confirmed gaps

- No Windows UI Automation adapter or accessible control-tree inspection exists. Current window inspection returns titles/bounds only.
- No generic control locators, control state/invocation patterns, or stale/ambiguous-element handling exist.
- No general mouse movement, click, double-click, drag, keyboard shortcut, window-management, or clipboard-read interaction contract is exposed as a desktop tool. Existing typing and scrolling helpers target the current foreground UI with no element targeting.
- OCR is optional, path-based and text-only; it does not return bounded text regions/coordinates to ground a visual action. Screen capture can persist to a caller-selected path.
- Existing screen, typing and browser shortcut tools have no distinct host permission scopes for observation versus interaction. They use the ordinary central executor, but registrations currently rely on default risk and empty scopes; action results do not establish that the intended UI state changed.
- Browser helpers do not provide browser session, tab, DOM, semantic locator, download, or authenticated-session handling. Existing file/application tools are reusable foundations for development workflows, but no single interaction strategy selects among app API, UIA, browser semantics and visual fallback.

## Proposed architecture and flow

Extend the existing desktop/browser tool registrations and central executor. Add small provider-independent interaction contracts plus Windows-specific adapters behind handlers; do not add another registry, executor, permission manager, or event bus.

1. Observe through the existing environment/application inventory, active-window metadata and capture helper. Add a Windows UIA adapter for windows, bounded control-tree snapshots, accessible properties and supported control patterns. Treat inaccessible fields as unavailable rather than guessing.
2. Resolve a requested target against a fresh UIA snapshot using stable metadata where available (window identity, AutomationId, name, control type, state). Reject ambiguous or stale targets. Use OCR/visual grounding only when UIA or a suitable application/browser API cannot expose the target; return bounded text, regions and capture timestamp, without retaining images by default.
3. Execute typed actions (invoke/select/set value/focus, pointer actions, keyboard, scroll, clipboard, and window operations) only through registered handlers dispatched by `ToolOrchestrator`. Prefer a suitable application API, then UIA, browser semantics, and visual coordinates as fallback. Do not add per-application hardcoding for generic operations.
4. Re-observe after each action and report evidence and uncertainty in the normalized result (for example, target still present, value changed, expected window active). A successful input event alone is not proof of task success. If the UI changed or evidence is insufficient, stop safely and return a recoverable failure for the caller; do not introduce IA-08 planning/retry loops.
5. Keep the feature incremental: first Windows observation/UIA, then UIA actions and verification, then bounded visual fallback and generic pointer/keyboard/window operations, then browser semantic automation and development-adapter integration where existing infrastructure permits.

## Reuse and affected files

Expected modifications:

- `app/tools/screen_tools.py`: preserve existing capture behavior while adding in-memory/bounded visual observation support or factoring a reusable capture boundary.
- `app/tools/registry.py`: register observation and action capabilities through existing `ToolSpec`/`ToolRegistry`; classify them with explicit permissions and risks.
- `app/tools/base.py` / `app/tools/orchestrator.py`: only if the audit during implementation proves a contract or execution extension is required. Prefer keeping adapters compatible with current schema, result, timeout and cancellation interfaces.
- `app/tools/browser_tools.py`: extend only for semantic browser control if a supported existing browser session interface is found; keep current helpers working.
- `app/tools/system_tools.py` and `app/environment/discovery.py`: reuse window/application inventory and add only missing window metadata collection, avoiding duplicate inventory.
- New focused modules likely: `app/tools/windows_uia.py` (Windows UIA adapter), `app/tools/desktop_interaction.py` (typed generic action handlers), and optionally `app/tools/visual_interaction.py` if fallback grows beyond the capture module.
- New tests under `tests/` for UIA contracts/adapters, locator resolution, action policy, verification and visual fallback. Update `docs/architecture/universal-tool-infrastructure.md` only where shared executor integration needs documenting; create `docs/architecture/computer-interaction.md` for IA-07 architecture and operator limitations.

Retain `ApplicationRegistry`, `ToolOrchestrator`, `PermissionManager`, the shared event bus and trace path. Do not change unrelated memory, voice, identity or orchestration modules.

## Security and authorization

- Define host-configured scopes that distinguish observation (for example `desktop.observe`) from interaction (`desktop.interact`); do not infer or grant scopes from model arguments or extension metadata.
- Observation may be registered read-only but still requires its observation scope. Keyboard, pointer, clipboard writes, window changes and control invocation require interaction scope and an explicit host risk classification. Actions with destructive, financial, account/security, external-send, or other sensitive effects must require confirmation or be blocked by policy; generic UI actions cannot reliably infer all consequences.
- Keep UAC/elevated windows out of scope for control unless the process has legitimate OS-level access. Never attempt to bypass secure desktop, application safeguards, or OS permission prompts.
- Bound tree depth/node count, OCR text, image dimensions, action duration and retries. Honor cooperative cancellation before side effects and between steps. Revalidate the target immediately before action.
- Do not persist screenshots, clipboard contents, OCR text or entered text in traces by default. Reuse IA-06 metadata-only events; include action type, target class/identifier only when non-sensitive, outcome and timing. Redact sensitive field values and allow observation to omit secure/password controls.

## Incremental stages

1. **Contracts and safe observation:** document schemas, scopes and redaction; expose active window plus bounded UIA snapshot; preserve existing capture/OCR fallback. Add mocked UIA contract tests and Windows-only smoke checks.
2. **Accessible interactions:** add generic element resolution and supported UIA patterns, keyboard/pointer/window actions as registered tools; implement revalidation, confirmation policy, cancellation and post-action checks.
3. **Visual fallback:** add fresh screenshot/OCR region grounding and coordinate actions only when semantic targeting is unavailable; require explicit interaction authorization and strict bounds. No unattended visual guessing.
4. **Browser/development adapters:** assess existing browser/session and development tools and add semantic browser interaction or adapter wrappers only where a stable interface exists. Route all resulting actions through the same tool executor and preserve existing file/terminal policy.
5. **Documentation and acceptance:** document interaction selection, supported APIs, limitations and Windows-specific behavior; run focused tests and safe local smoke checks.

## Focused tests and acceptance criteria

- Mock UIA snapshots cover window enumeration, accessible properties, bounded trees, unavailable providers, inaccessible controls and supported Invoke/Value/Selection patterns.
- Locator tests cover exact/stable matches, ambiguous matches, stale bounds/state, disappeared windows, disabled controls and fresh-snapshot revalidation.
- Authorization tests prove observation and interaction scopes are independent, missing grants deny, mutating actions require confirmation, blocked actions never execute, and no alternate route bypasses `ToolOrchestrator`.
- Adapter tests cover pointer/keyboard argument bounds, sensitive-field exclusions, cancellation/timeouts, handler errors, normalized results, metadata-only event traces and post-action verification success/failure.
- Visual tests use synthetic screenshots/OCR outputs to validate region coordinates, confidence/ambiguity handling, stale-capture rejection and no implicit image persistence. Do not require cloud vision or auto-download OCR models.
- Regression tests cover current screen capture/OCR, app discovery/launch, browser shortcuts and IA-06 authorization contracts. A Windows-only manual smoke test should use a benign target app and non-destructive control, and report separately from mocked tests.
- Acceptance: VESPER can inspect a supported Windows window and its controls, operate a uniquely resolved accessible control through an authorized registered tool, use visual grounding only as a declared fallback, and report whether the post-action state was observed. Unsupported/elevated/ambiguous states fail closed.

## Windows and hardware constraints

Target the existing Windows 11 environment and Python runtime. Prefer native Windows UI Automation through a maintained dependency already present in the environment; dependency inspection found no declared UIA-specific package, so implementation should first assess the available Windows accessibility/COM bindings and add a dependency only if the adapter cannot be maintained safely without one. Existing optional capture/OCR packages are runtime-probed; Tesseract may also require a separately installed executable/data files. Keep OCR local and optional.

Account for UIA provider quality differences, DPI scaling, mixed-DPI/multiple monitors, coordinate origins (including negative monitor coordinates), session locks, secure desktop/UAC, remote/virtualized windows and controls that expose no accessibility tree. Use bounded snapshots and on-demand screenshots to fit laptop CPU/RAM; do not assume a dedicated GPU or download models. UIA and visual actions must report unsupported states rather than presenting unreliable coordinates as verified targets.

## Out of scope

IA-08 autonomous planning/task decomposition and multi-step execution; IA-09 experience learning/proactivity; IA-10 remote access/integrations; new tool execution or permission frameworks; bypassing OS security; application-specific hardcoding; full visual autonomy.
