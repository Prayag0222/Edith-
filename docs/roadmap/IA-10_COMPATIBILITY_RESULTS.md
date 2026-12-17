# IA-10 Windows Compatibility Evidence

Run on the Windows 11 host in the local interactive session, 2026-12-16. The checks used the existing application discovery and tool execution paths. No full suite, external APIs, message sending, publishing, downloads, installs, or production remote listener were used.

## Installed application inventory

Discovery returned 850 executable entries. Sources completed successfully: Start Menu (74), App Paths (33), uninstall metadata (13), and PATH (730). PATH entries include command-line tools and duplicate aliases, so the total is an executable inventory rather than 850 distinct launchable desktop applications.

| Category | Discovered representatives | Live execution evidence |
|---|---|---|
| Category | Discovered candidates | Live execution evidence |
|---|---|---|
| Browsers (3) | Brave, Google Chrome, Microsoft Edge | Chrome window observed in UIA inventory; no browser action performed |
| Development (1) | Visual Studio Code | Existing VS Code window observed; no project command run |
| File manager (1) | Windows Explorer | Not launched |
| Text editor (1 name, four executable aliases) | Notepad | Exact executable path now resolves; launch call succeeded; UIA saw a Notepad window titled `server.log - Notepad`, likely a restored/existing session. It was not inspected or edited and was left open. |
| Office (5) | Excel, Word, PowerPoint, OneNote, Send to OneNote | Not launched |
| Media (3) | Audacity, Windows Media Player Legacy, VLC | VLC launch returned success and UIA observed `VLC media player`; control-tree inspection and the bounded close action failed through UIA, so controls were not verified and the window may remain open |
| Communication (1) | Microsoft Teams | Not launched |
| System utilities (2) | Magnify, Task Manager | Not launched |
| Productivity (4) | Redis Insight, Postman, TreeSize, Adobe Acrobat | Not launched |

UIA enumerated six live top-level windows, including Chrome, Visual Studio Code, ChatGPT Classic, NVIDIA overlay and Program Manager. A screenshot was captured through the registered tool using `mss`; it was not saved. A bounded process query returned five process records. No OCR text was retained. Mouse, keyboard, browser form interaction, and application control activation were not live-tested because the foreground UI included user content and unknown controls.

## Temporary filesystem workflow

The new compatibility harness created an ephemeral directory and exercised registered capabilities through `ToolOrchestrator` with only that directory approved. Six operations succeeded and were independently verified: create, read, append/edit, overwrite after confirmation, rename/move after confirmation, and read after rename. The harness recorded authorization status and verification booleans only; file contents were not recorded. The temporary directory was removed automatically.

Generic create-directory and copy-file operations are not registered capabilities and remain unsupported. The harness reports both as unsupported instead of performing raw filesystem operations and claiming VESPER support.

## Defects found and corrected

- Exact executable paths were scored as substring queries and could be reported ambiguous when an application had multiple aliases. Resolver now checks normalized exact paths first. Name-only `notepad` remains ambiguous when multiple executables match, as intended.
- Live UI Automation used `text=True` subprocess pipes but drained into a `bytearray`, causing a thread exception and invalid JSON on the real Windows session. The reader now encodes text chunks before applying the byte limit.
- `system_tools.list_processes()` had its process iteration code after an unconditional return in `get_environment_snapshot()`, leaving process listing empty. The bounded process iterator is restored to the correct function.

## Evidence classes and limitations

- **Mock/unit:** focused pytest coverage of UIA stream handling, application path resolution, risk policy, filesystem harness semantics, extension security, integrations, and remote sessions.
- **Live local:** installed-app enumeration, local process listing, unsaved screenshot capture, Notepad/VLC launch, UIA top-level window observation, and temporary filesystem operations through registered tools.
- **Not verified:** broad per-application UIA/OCR behavior, real typing/clicking, browser automation against a live session, external connectors, remote communication from another device, production TLS certificates/firewall, installed-app launch across every category, copy/directory creation, or full end-to-end multistep workflows.

These observations support only the named host/session and operations. They do not establish support for every discovered application or Windows environment.
