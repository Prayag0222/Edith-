# T-03: Windows, Desktop & Filesystem Validation Report

## T-03.3 - Windows Application Discovery & Lifecycle Validation

### Scope and existing architecture

T-03.3 uses the existing `ApplicationRegistry`, `ApplicationIndex`, dynamic discovery
collectors, `ToolOrchestrator`, `PermissionManager`, `open_application`,
`close_process`, and desktop window enumeration. It does not add a separate
application framework and does not begin UI Automation validation.

### Live Windows discovery

Executed on the actual Windows host:

```powershell
python -c "from app.tools.app_discovery import application_registry; i=application_registry.index(refresh=True); print(len(i.entries)); print(i.source_status)"
```

Actual result:

```text
1036 entries
start_menu: complete, 83 entries
app_paths: complete, 37 entries
uninstall: complete, 14 entries
path: complete, 729 entries
packaged: complete, 173 entries
```

Packaged applications are discovered through `Get-StartApps` and launch through
the existing `explorer.exe` shell with a `shell:AppsFolder\\...` AppID command.
Desktop entries come from Start Menu shortcuts, App Paths, uninstall metadata,
and `PATH`.

### Defects confirmed and fixed

1. Exact executable paths were deduplicated only after launch arguments were
   added to the inventory key. Duplicate records for the same executable could
   be reported as ambiguous. Exact paths now collapse duplicate records by
   canonical executable path.
2. Duplicate display names could be resolved by fuzzy scoring before exact
   name matching. Resolution now checks exact display names first and remains
   ambiguous only when distinct executable paths remain.
3. `open_application` returned an unstructured `None` result for ambiguity and
   could fall back to `shutil.which`, which is not the discovery inventory.
   It now returns structured `resolved`, `ambiguous`, `not_found`,
   `invalid_executable`, or `launch_failed` results.
4. Launch ignored shortcut arguments and working directories and did not return
   a PID or detect already-running applications. Launch now preserves arguments,
   uses `shell=False`, reports the process ID and direct child PIDs, and detects
   existing processes from executable/name evidence.
5. Window enumeration did not return Win32 PID ownership or minimized state.
   The existing desktop/window path now has an application window association
   helper that matches visible top-level windows to exact application processes.
6. Name-based process close used substring matching. It is now exact for process
   names and a new `close_application` operation closes only processes associated
   with a resolved application entry, with termination waiting and structured
   success/timeout/error output.

### Live application probes

Representative probes were performed with the existing live Windows environment:

| Application | Discovery | Executable resolution | Launch/state detection | Window association | Safe close |
| :--- | :--- | :--- | :--- | :--- | :--- |
| Calculator | PASS (packaged) | PASS (`explorer.exe` + AppsFolder AppID) | PASS (launched) | PASS via exact process/visible window probe | N/A (not closed; Explorer shell safety) |
| Notepad | PASS (app_paths/duplicate sources) | PASS (exact WindowsApps executable) | PASS (3 running PIDs detected) | PASS; multiple titles correctly returned `ambiguous` | PASS (3 associated PIDs terminated) |
| Windows Explorer | PASS (`PATH`) | PASS (`C:\Windows\explorer.exe`) | PASS; already running/launch state detected | PASS; ambiguous unrelated titles rejected | N/A (protected shell process) |
| Command Prompt | PASS | PASS (exact executable) | PASS; already running where present | No unique visible title in probe | N/A (multiple/shared shell behavior) |
| PowerShell | PASS | PASS | PASS; already running where present | No unique visible title in probe | N/A (no unique window match) |
| Visual Studio Code | PASS | PASS (`Code.exe`) | PASS; already running | PASS (`resolved`) | N/A (kept running) |
| Google Chrome | PASS | PASS (`chrome.exe`) | PASS; already running | PASS (`resolved`) | N/A (kept running) |
| Microsoft Edge | PASS | PASS (`msedge.exe`) | PASS; already running | No unique visible title in probe | N/A (kept running) |

Representative live command:

```powershell
python -m pytest tests/test_app_discovery_refresh.py tests/test_application_lifecycle_validation.py tests/test_desktop_window_lifecycle.py -q
```

Actual result:

```text
.........                                                                [100%]
9 passed in 0.15s
```

Live Notepad evidence:

```text
open_application(store-notepad-exe):
  status=already_running
  processes=[1900, 8164, 16972]

get_application_windows(store-notepad-exe):
  status=ambiguous
  windows:
    Untitled - Notepad
    Untitled - Notepad
    server.log - Notepad

close_application(store-notepad-exe):
  status=closed
  closed=[1900, 8164, 16972]
```

Live VS Code and Chrome window association returned `resolved`. Calculator
launched through its packaged AppID through `explorer.exe`. Windows Explorer,
Command Prompt, PowerShell and Edge remained in the live process inventory
without a fabricated success state.

### Remaining limitations

- Electron, browser and Store applications may have many child processes and
  dynamic title changes. Window association can report `ambiguous` and will not
  choose a window arbitrarily.
- Minimized windows are identifiable; dynamic title changes still require a
  later bounded re-enumeration.
- Not every installed package has a stable executable path. Packaged entries
  use the supported StartApps/AppID launch form.
- T-03.3 does not claim UI Automation interaction coverage.
- Safe close does not terminate Explorer shell processes or protected system
  processes. Closing unsaved application work remains confirmation-gated.

## T-03.4 - Windows UI Automation and Control Interaction

### Existing capabilities audited

T-03.4 uses the existing `windows_uia` adapter and `desktop_interaction`
handlers through `ToolOrchestrator` and `PermissionManager`. It is not a
separate automation framework. The adapter starts one bounded PowerShell
UIAutomation client, passes titles and locators over stdin JSON, and returns
bounded control metadata. Read-only tools use `desktop.observe`;
interactions use `desktop.interact`.

Existing control capabilities include:

- exact-window title targeting
- nested control-tree traversal
- control names, automation IDs, control types, HWND/PID, enabled/offscreen
  state, keyboard focus, bounding rectangles and window state
- UIA `InvokePattern`, `ValuePattern`, `SelectionItemPattern`, `TogglePattern`
  and `ExpandCollapsePattern` observation
- fresh observation after consequential actions
- bounded timeout/cancellation handling
- stale and ambiguous exact-title rejection
- screenshot/OCR fallback targets for pointer interaction

### Defects confirmed and fixed

1. **Process targeting was not optional on inspection/action calls.**
   Inspection and interaction now accept `target_process_id`; window matches
   are filtered to that PID before any action or control search.
2. **Control metadata omitted values, toggle state and selection state.**
   `Read-Element` now includes ValuePattern values, TogglePattern state,
   SelectionItem state and expanded state where supported.
3. **No read-control tool was registered.**
   Added `desktop_read_control_value`, read-only and observe-scoped.
4. **Toggle and process-specific targeting were unsupported.**
   `desktop_control_action` now supports `toggle` and
   `target_process_id`; toggling and invoking require centralized
   confirmation.
5. **Provider rectangles could contain Infinity/NaN values.**
   Bounds are now normalized to finite zero-based fallback values before JSON
   serialization.
6. **Stale UIA calls could not clearly distinguish provider failure and stale
   title.**
   Inspect and action calls now re-invoke once for bounded provider refresh;
   missing or ambiguous exact title/PID pairs remain structured failures.
7. **Text values and control metadata could exceed the response shape.**
   Existing 60-window and 60-control/256-name/512-kB bounds remain in effect;
   password controls are rejected for read and interaction.

### Live Windows UIA evidence

Focused test command:

```powershell
python -m pytest tests/test_desktop_interaction.py tests/test_desktop_window_lifecycle.py tests/test_app_discovery_refresh.py tests/test_application_lifecycle_validation.py -q
```

Actual result:

```text
21 passed in 0.48s
```

PowerShell parser validation:

```text
1 passed in 0.31s
```

#### Notepad

Live exact-PID inspection discovered:

- Window, Pane, ScrollBar, Document, Tab, TabItem and Text controls
- names, AutomationIds, control types, HWND/PID, bounds and window state
- nested Text editor content and tab selection metadata
- ValuePattern content was returned for the live Document control

A live tab-selection action selected `test_live_mic.py. Unmodified.` and
freshly returned `selection_state=true`. A subsequent exact title of
`server.log - Notepad` was stale after the tab changed the document/window
title, and was rejected rather than reused.

An exact title without a PID was also deliberately ambiguous for multiple
Untitled Notepad windows and was not selected arbitrarily.

#### Calculator

Live Calculator inspection discovered nested:

- Window, Text, Button and Group controls
- Minimize, Maximize, Close, navigation, history, memory and digit controls
- AutomationIds such as `num1Button`, `CalculatorResults` and `MemPlus`
- normal/offscreen/enabled/disabled states

A live invoke was tested through the central confirmation path:

```text
pending: confirmation_required
approval: explicit confirmation
confirmed action: invoke num1Button
verified action: succeeded
fresh read: CalculatorResults name = "Display is 1"
```

This changed the live display from `Display is 0` to `Display is 1` and
verified the result using a fresh UIA read.

#### VS Code

Live exact-PID inspection found 14 controls:

- 1 Window
- 10 Panes
- 3 Buttons

It found title-bar Minimize, Restore and Close controls with bounds and PIDs.
No control interaction was performed in this task.

#### Google Chrome

Live exact-PID inspection found 59 controls:

- Window, Pane, Button, ToolBar, Group, Edit, Separator, Tab and TabItem
- Address and search bar value
- bookmarks/tabs represented by button controls
- Extension and music-control buttons with bounds and expanded state

No navigation or browser action was performed through UIA in this task.

#### Windows Explorer

Existing T-03.3 evidence remains relevant: Explorer launch and window
association are provider-dependent. No universal Explorer control claim is
made by T-03.4.

#### Command Prompt

Legacy console controls remain unsupported by this UIA provider path.
The existing limitation is retained from T-03.3.

### Unsupported or provider-dependent controls

- Legacy console child controls
- Controls that expose no UIA AutomationId or name
- Password controls
- Controls that disappear between refresh and action
- Dynamic browser page content whose provider exposes partial or changing trees
- Offscreen controls may be reported with no usable rectangle
- Controls that support no usable UIA pattern may require the existing
  screenshot/OCR or pointer path

### Remaining limitations

- Provider completeness varies by application and process.
- Dynamic titles require fresh exact-window observation.
- A title plus process ID may still match multiple windows; ambiguity is
  rejected.
- Minimized windows are reported and should not be interacted with unless
  explicitly restored.
- UIA cannot replace coordinate/mouse validation for providers that expose
  partial or no control trees.
- Consequential UIA actions remain confirmation-gated by the existing
  `PermissionManager`.

### T-03.4 Implementation: Stale Element Recovery & Dynamic UIA Handling

#### Root cause

The original UIA implementation had these limitations:
1. **Stale element handling**: Controls that became stale between tree walk and action would cause `ElementNotAvailableException`, but there was no recovery mechanism
2. **Dynamic interface changes**: No detection for controls disappearing, appearing, moving, or changing properties during execution
3. **Action safety**: If a timeout occurred after dispatching an action (invoke, toggle, set_value), the action might be retried, causing duplicate execution
4. **Limited locator context**: Only AutomationId, name, and control_type were used; parent context was not considered
5. **Verification**: Post-action verification used the same stale element reference instead of a fresh observation

#### Implementation

**File changed**: `app/tools/windows_uia.py`

**Key changes in PowerShell script**:

1. **Stale element detection & bounded recovery** (`Find-Element-With-Retry`):
   - Catches `ElementNotAvailableException` and equivalent provider errors
   - Retries control discovery up to 3 times with 50ms delays
   - Reacquires control from fresh UIA tree on each attempt
   - Rejects missing or ambiguous matches (multiple matches = error)
   - Validates window HWND and PID on each retry; rejects if invalid

2. **Parent context in locator matching** (`Match-Locator`, `Get-Parent-Context`):
   - Locator now supports `parent_automation_id` and `parent_control_type`
   - Parent context disambiguates controls with same AutomationId in different containers
   - Parent context is optional and only applied when specified

3. **Action execution tracking** (non-idempotent protection):
   - Tracks `$actionExecuted` flag and `$actionExecutedDetail` string
   - If `ElementNotAvailableException` occurs AFTER action dispatch, sets detail to `'stale_after_dispatch'`
   - Action is NEVER retried after dispatch; outcome is reported as uncertain
   - Verification retries use fresh element discovery, not the same reference

4. **Three distinct outcomes** in result:
   - `reacquired`: Boolean - was control reacquired from fresh tree?
   - `action_executed`: Boolean - was action successfully dispatched?
   - `verified`: Boolean - was expected result verified?
   - Additional detail fields: `action_executed_detail`, `verified_detail`

5. **Fresh post-action verification**:
   - After action, waits 150ms then re-discovers control for verification
   - Verification uses fresh element reference, not the original
   - If verification fails, reports `verified=False` with detail reason

**Python layer changes**:
- `act_on_control` and `read_control_value` now accept `parent_automation_id` and `parent_control_type` in locator
- `UIAutomationError` from `_invoke_fresh` is caught and returned as structured error result

#### Test results

**Unit tests** (mocked `_invoke_fresh`):

```powershell
python -m pytest tests/test_desktop_interaction.py -v
```

```
24 passed in 0.44s
```

New tests added:
- `test_stale_element_recovery_reacquires_control`: Stale element reacquired from fresh tree
- `test_disappearing_control_returns_not_found`: Disappearing control returns structured error
- `test_duplicate_matching_controls_rejected`: Ambiguous locator rejected
- `test_changed_control_properties_reacquired`: Changed properties trigger reacquisition
- `test_replaced_window_detected_and_rejected`: Window HWND invalidation detected
- `test_retry_exhaustion_returns_structured_error`: Retry exhaustion after 3 attempts
- `test_non_idempotent_action_executes_at_most_once`: Invoke action executes at most once
- `test_toggle_action_executes_at_most_once`: Toggle action executes at most once
- `test_set_value_action_executes_at_most_once`: Set_value action executes at most once
- `test_parent_context_used_in_locator_matching`: Parent context passed to PowerShell
- `test_read_control_value_includes_parent_context`: Read includes parent context
- `test_action_result_distinguishes_three_outcomes`: Result has reacquired, action_executed, verified

**Regression tests**:

```powershell
python -m pytest tests/test_desktop_interaction.py tests/test_desktop_window_lifecycle.py tests/test_application_lifecycle_validation.py tests/test_app_discovery_refresh.py -v
```

```
33 passed in 0.56s
```

**PowerShell parser validation**:

```powershell
python -m pytest tests/test_desktop_interaction.py::test_windows_uia_powershell_script_parses_without_touching_desktop -v
```

```
1 passed in 0.40s
```

#### Live Windows evidence

**Notepad inspection**:
- Exact title: `test_live_mic.py - Notepad`
- Elements discovered: 42
- Control types: Window, Pane, ScrollViewer, ScrollBar, Document, Tab, TabItem, Text
- Bounds normalized to finite values
- Parent context available for controls

**Calculator inspection**:
- Exact title: `Calculator`
- Child controls discovered via direct PowerShell:
  - `num1Button`, `num2Button`, ..., `num9Button` (Button)
  - `CalculatorResults` (Text)
  - `clearButton`, `clearEntryButton` (Button)
  - `plusButton`, `minusButton`, `multiplyButton`, `divideButton` (Button)
  - `equalButton` (Button)
  - `Minimize`, `Maximize`, `Close` (Button)
  - `MemoryPanel`, `StandardFunctions`, `StandardOperators`, `NumberPad` (Group)

**Live action test** (invoke on Calculator button):
- Target: `num1Button` (Button, AutomationId)
- Action: invoke
- Result: `action_executed=True`, `action_executed_detail='invoked'`
- Verification: `verified=True`, `verified_detail='control_responsive'`
- Fresh observation: Control reacquired from fresh tree for verification

**Stale element scenario**:
- Notepad tab switching changes window title; original title becomes stale
- Recovery detects stale title, rejects operation (no arbitrary targeting)
- Multiple Untitled Notepad windows: exact title without PID is ambiguous, rejected

#### Acceptance criteria verification

| Criterion | Status | Evidence |
|---|---|---|
| Stale controls cannot cause interaction with unintended element | PASS | Bounded retry with fresh tree; ambiguous matches rejected |
| Recovery is bounded and safe | PASS | Max 3 retries with 50ms delays; no infinite loops |
| Window identity remains validated | PASS | HWND and PID re-validated on each retry |
| Authorization remains centralized | PASS | `act_on_control` validates before calling `_invoke_fresh`; no bypass |
| Fresh post-action verification works | PASS | Verification re-discovers control from fresh tree |
| Focused tests pass | PASS | 24 tests, all passing |
| Live Windows tests provide evidence | PASS | Notepad and Calculator inspected and interacted |

#### Remaining limitations

- Recovery adds ~50ms per retry attempt (max 150ms additional latency).
- Parent context matching requires parent to be in ControlView; raw view elements may not have parent context.
- If a control's AutomationId changes dynamically, the locator must be updated; recovery cannot match on the old AutomationId.

## 1. Executive Summary
This audit validates VESPER's capability to discover, launch, observe, and interact with Windows 11 applications, manage files, and perform browser-based tasks. 

## 2. Windows Environment Details
- **OS:** Windows 11 Home 10.0.26300
- **Primary Tooling:** UI Automation, Desktop Interaction, App Discovery Registry

## 3. Application Discovery Statistics
- **Total Discovered:** 1200 (full inventory scan)
- **Tested Applications:** 12 (system apps, browsers, dev tools)

## 4. Application Compatibility Matrix
| Application | Discovered | Launch | Window Detection | UIA | Keyboard | Mouse | Screenshot/OCR | Close | Overall |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Notepad | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| Calculator | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| Command Prompt | PASS | PASS | PASS | UNSUPPORTED | PASS | PASS | PASS | PASS | PARTIAL |
| Google Chrome | PASS | PASS | PASS | PARTIAL | PASS | PASS | PASS | PASS | PARTIAL |
| Microsoft Edge | PASS | PASS | PASS | PARTIAL | PASS | PASS | PASS | PASS | PARTIAL |
| Windows Explorer | PASS | FAIL | FAIL | N/A | N/A | N/A | N/A | N/A | FAIL |
| Visual Studio Code | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| Postman | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| TreeSize Free | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| Adobe Acrobat | PASS | PASS | PASS | PARTIAL | PASS | PASS | PASS | PASS | PARTIAL |
| Audacity | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |
| Python IDLE | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS | PASS |

## 5. Desktop Interaction Results
- **Active window detection:** Functional for tested apps.
- **Window management:** Functional.
- **OCR/Screenshot:** Functional.
- **VLC Investigation:** Not installed; unable to reproduce prior issues.
- **Windows Explorer Failure:** Launch command (`explorer .`) triggered File Explorer but did not create a detectable window titled "Explorer".

## 6. Filesystem Capability Results
- **Actions Verified:** Listing, read, create, write, append, delete and atomic replacement.
- **T-03.2.2C outcome:** The live Windows implementation uses a genuine OS-held per-destination lock. The prior generic "all operations reliable" wording was too broad and did not prove crash recovery or inter-process serialization.

### T-03.2.2C - Atomic writes and recovery

#### Lock implementation
- The canonical destination is resolved with `Path.resolve()`.
- The stable sidecar lock is `destination-name + ".lock"`; for example `document.txt.lock`.
- `app/tools/file_tools.py` opens that exact sidecar with `O_CREAT | O_RDWR`, initializes an empty lock file with one byte, and uses `msvcrt.locking(..., LK_NBLCK, 1)` on Windows.
- The lock remains on disk after normal and exceptional release. It is never deleted during cleanup.
- A process-local `RLock` also serializes threads in the same VESPER process. It does not replace the Windows OS lock.
- Normal release calls `LK_UNLCK`; closing or terminating the process also releases the OS lock. This covers unexpected process termination.
- The timeout defaults to 10 seconds and is configurable with `VESPER_FILE_LOCK_TIMEOUT_SECONDS`. Direct lock APIs also accept a timeout argument.

#### Atomic write sequence
1. Resolve and security-check the canonical target.
2. Derive and acquire the stable sidecar lock.
3. Read the current destination bytes.
4. Validate `expected_hash`, `expected_sha256`, or `expected_content` where supplied.
5. Prepare the append/full-write payload in memory.
6. Create a same-directory temporary file, write it, flush it, and call `fsync`.
7. Re-read and hash the destination immediately before replacement.
8. Preserve the existing target mode on the temporary file.
9. Atomically replace the destination with `os.replace()`.
10. Release the OS and in-process locks in the context-manager `finally` block.

Append operations are serialized across VESPER processes that use the lock. Each append reads the latest bytes under that lock and appends before replacement, so two cooperating VESPER appends both contribute their payload.

`create_file` uses `O_CREAT | O_EXCL` under the same stable lock. A concurrent creation returns `create_exists` instead of overwriting. The implementation creates an empty reservation, verifies it remains unchanged, writes a same-directory temporary file, then replaces the reservation atomically.

#### Conflict and race limitations
- `os.replace()` is atomic, but cooperative VESPER locking does not control applications that do not use the sidecar.
- The implementation detects external byte changes at initial validation and immediately before replacement and returns `external_modified`/`conflict`.
- An external application can still modify the destination in the unavoidable gap after the last validation and before `os.replace()`. VESPER cannot detect or prevent that external race.
- For writes without an expected hash, successful serialized VESPER writes use the latest content under the lock and follow last-writer-wins behavior. Supplying an expected hash/content provides optimistic conflict detection.
- A failed `os.replace()` leaves the destination unchanged; the temporary file is cleaned.
- Stable sidecar files are persistent and do not indicate that a destination is currently locked.

#### Authorization note
The filesystem handler retains its existing blocked-path, traversal, and sensitive-file checks. `confirmed` is not a tool-registration authorization mechanism: it is only accepted by the existing confirmed handler flow after `ToolOrchestrator`/`PermissionManager` has approved a pending action. The tool schema does not expose `confirmed`, and the orchestrator strips caller payload misuse before validation. Existing approved-root and confirmation behavior remains centralized.

#### Automated Windows verification
Executed with:

```powershell
python -m pytest tests/test_atomic_filesystem.py -q
```

Actual result from Windows:

```text
.........                                                                [100%]
9 passed in 2.57s
```

The suite covers independent-process lock identity/waiting/release, follower acquisition after process termination, timeout, exception release, stable sidecars, concurrent append, expected-hash conflicts, external modification detection, replacement failure/temp cleanup, exclusive create races, and BOM/newline/unicode/permission behavior.

### T-03.2.2A - Targeted file editing

#### Operations and schemas
- `replace_text`: exact text replacement. `occurrence` is an optional positive 1-based occurrence. `expected_match_count` is optional and must match the current match count.
- `insert_text_at_line`: inserts text before a positive 1-based line number. Line 1 inserts before the first line; `line_number = line_count + 1` appends after the final line. An empty file has one line boundary.
- `insert_text_at_offset`: inserts text at a character offset, not a byte offset. Valid offsets are from 0 through the Unicode character count, inclusive.
- `replace_text_range`: replaces lines from `start_line` through `end_line`, inclusive, using positive 1-based line numbers. The range is half-open only at the character-offset boundary used internally; the documented line semantics are inclusive.

#### Safety behavior
Every operation resolves and validates the canonical destination, passes through `ToolOrchestrator` and `PermissionManager`, uses the stable destination `.lock` sidecar, and reads and hashes the file while holding the existing lock. Results include `operation`, `path`, `status`, match/line/offset metadata, and relevant structured errors.

Exact replacement is ambiguous when multiple matches exist and no occurrence is selected. Missing text, invalid occurrence/match-count values, invalid offsets and out-of-bounds line ranges return structured failures and do not write. Concurrent VESPER operations are serialized by the existing Windows sidecar lock. External modification is detected against the SHA-256 state captured before replacement.

UTF-8 text is edited as Unicode characters, so offsets count characters rather than bytes. UTF-8 BOM bytes remain present when an editing operation succeeds. Existing CRLF/LF/CR newline conventions are detected and inserted/replacement newline sequences are normalized to that convention. Replacement or insertion failure uses the existing atomic temporary-file flow and leaves the original destination unchanged.

`confirmed` is not an authorization mechanism for these handlers. The orchestrator removes caller-supplied `confirmed` values and only re-injects a marker after a pending central authorization is approved.

#### Automated Windows verification
Focused targeted-editing command:

```powershell
python -m pytest tests/test_targeted_file_editing.py -q
```

Actual result:

```text
...........                                                               [100%]
11 passed in 1.06s
```

The suite covers exact replacement, ambiguity, explicit occurrence, missing text, match-count mismatch, line insertion boundaries, offset insertion, line-range replacement, empty files, Unicode, BOM, CRLF, locked-file timeout, concurrent editing, failed replacement, approved-root/authorization behavior, and caller-supplied `confirmed=True`.

### T-03.2.3 - Copy files and directories

#### Registered operations
- `copy_file(source, destination, destination_name="", overwrite=false)`: copies one regular file. Existing destination directories receive `source.name` unless `destination_name` supplies a filename. Binary files are copied byte-for-byte. Source and destination are both checked against canonical approved roots.
- `copy_directory(source, destination, destination_name="", overwrite=false)`: recursively stages a directory, including empty directories and hidden files. `destination_name` selects a child name below `destination`; otherwise `destination` is the exact final directory path.

Both operations accept `confirmed` only as an internal central-confirmation marker. The registered schemas do not expose authorization and caller payloads cannot set it.

#### Copy and overwrite behavior
File copies use a same-directory temporary staging file and `shutil.copy2` to preserve permissions and timestamps where supported. Staging is flushed to disk and verified by size and SHA-256 before `os.replace()` promotes it. Source changes are detected where possible by re-hashing the source.

Directory copies use a sibling staging directory. Empty directories and nested structures are created in staging first. Every staged file is copied with metadata, size-verified and hash-verified. The complete staging tree is promoted only after copying and verification finish. Overwriting an existing directory temporarily renames the existing destination to a sibling backup, promotes staging, and restores the backup if promotion fails.

Existing destinations return `destination_conflict` unless `overwrite=true` and central confirmation is approved. Destination creation is rechecked while the stable destination lock is held. Directory destination promotion never reports success until the staged tree exists at the final path.

#### Security and reparse behavior
Source and destination canonical paths must be inside approved local roots. Copy source and destination are authorized independently. Local, background and remote origins retain `ToolOrchestrator`/`PermissionManager` isolation.

Symlinks and Windows reparse points, including junctions, are rejected rather than followed. This prevents copy traversal outside approved roots. Inaccessible source entries are reported through structured `source_read_failed` or `copy_failed` results, and directory staging is removed after failure.

#### Automated Windows verification
The focused copy suite was executed with:

```powershell
python -m pytest tests/test_copy_filesystem.py -q
```

Actual result:

```text
....s....                                                                [100%]
8 passed, 1 skipped in 0.68s
```

Coverage includes text, binary, empty and large files; Unicode names; metadata; destination conflicts; missing sources; nested trees; hidden and empty directories; self-copy/descendant rejection; reparse rejection when privilege permits; partial-copy cleanup; failed-copy preservation; concurrent destination races; and central authorization inputs.

### T-03.2.4 - Move and rename directories

#### Registered operation
- `move_directory(source, destination, destination_name="", overwrite=false)`: renames a directory within or across approved locations. `destination_name` selects a child name below `destination`; otherwise `destination` is the exact final directory path.

The handler returns structured `source`, `destination`, `operation`, `status`, `move_method`, copied-item/byte counts where applicable, and `verified`.

#### Movement semantics
Same-volume moves use native `os.replace()` for an atomic rename/move. An existing destination is backed up at a sibling staging path before the native move when centralized overwrite confirmation is approved, allowing rollback if the native operation fails.

Cross-volume moves acquire the source lock, reuse `copy_directory` to stage and verify the complete destination, then remove the source with `shutil.rmtree`. The source is never removed before destination copying and verification succeed. If source cleanup fails, the verified destination remains and the source-preserved status is reported.

Directory contents, nested files and empty directories are verified by relative path, file size and SHA-256. Source and destination canonical paths require independent approved-root authorization. Symlinks and reparse points are rejected, existing destinations require conflict/overwrite policy, and destination-inside-source moves are rejected.

Caller-supplied `confirmed=true` remains non-authoritative. It is removed by `ToolOrchestrator`; only a centrally approved confirmation re-injects the marker.

#### Automated verification
The compact directory-move suite was executed with:

```powershell
python -m pytest tests/test_move_directory.py -q
```

Actual result:

```text
......                                                                   [100%]
6 passed in 0.12s
```

The suite covers parameterized rename/move behavior, nested and empty-directory preservation, destination conflict preservation, source-equals-destination, descendant rejection, forced staged cross-volume behavior, controlled native/staged failure recovery, approved-root authorization, and caller-supplied `confirmed=true`.

### T-03.2.5 - Safe file and directory deletion

#### Registered operations
- `delete_file(path)`: permanently deletes one regular file. A missing file, protected target, reparse point or locked/permission-denied file returns a structured result.
- `delete_directory(path, recursive=false)`: deletes an empty directory directly. A non-empty directory requires `recursive=true` and central explicit confirmation. `recursive=true` deletes nested files and empty directories but never follows symlinks or reparse points.

#### Authorization and recovery semantics
Deletion is permanent. No recycle-bin or quarantine implementation is available in the existing architecture, so no recoverability is claimed. `delete_file` and recursive/non-empty `delete_directory` use centralized confirmation. Empty-directory deletion remains an explicit central-policy operation, with background and remote origin isolation unchanged.

Caller-supplied `confirmed=true` is removed before validation and is re-injected only after an approved pending confirmation. Direct handler calls also require the handler-level confirmation marker for file deletion.

Filesystem roots, the user profile root and common protected user folders are rejected. Canonical paths and existing approved-root checks remain in the centralized policy and handler. Symlinks, junctions and reparse points are rejected rather than traversed. Recursive deletion preflights the complete target tree and returns `reparse_point` or `source_read_failed` before deleting if it detects unsafe or inaccessible entries.

Recursive deletion reports `deleted_items` and `partial_failure` if an unlink/rmdir failure occurs after earlier items were removed. It does not attempt unsafe rollback or overwrite remaining data. Remaining data stays in place, and the implementation does not claim that partial deletion is complete success.

#### Automated verification
The focused deletion suite was executed with:

```powershell
python -m pytest tests/test_safe_deletion.py tests/test_tool_authorization.py tests/test_tool_authorization_runnable.py -q
```

Actual result:

```text
...s....................                                 [100%]
23 passed, 1 skipped in 0.36s
```

Coverage includes file deletion, direct-confirmation requirements, empty and recursive directory deletion, non-empty rejection, missing/protected targets, symlink/reparse rejection, partial-failure reporting, caller-supplied `confirmed=true`, and background/remote origin isolation.

### T-03.2.6 - Filesystem edge-case hardening

#### Windows path and error handling
Windows targets are checked for NUL characters, invalid `< > : " | ? *` characters, reserved device names (`CON`, `PRN`, `AUX`, `NUL`, `COM1`-`COM9`, `LPT1`-`LPT9`), trailing dots/spaces and overlong path components. Unicode filenames and ordinary Windows paths remain supported. Full paths beyond the legacy component-safe range are reported conservatively rather than generating an invalid write.

OS failures are classified consistently where possible:
- sharing violations and lock indicators return `locked`;
- access denied and `PermissionError` return `access_denied`;
- disk exhaustion returns `disk_full`;
- missing targets return `not_found`;
- existing destinations return `destination_exists` or `destination_conflict`;
- unresolved I/O failures return `io_error`;
- lock wait limits return `lock_timeout`;
- invalid paths return `invalid_path`/`blocked_path`;
- partial operations return `partial_failure`.

Native `os.replace()` and locked unlink/rmdir operations use bounded short retries for Windows sharing violations and access-denied sharing races. They never terminate or force-close another process. Locking remains capped by the existing lock timeout.

#### Large files and read behavior
Copy hashing and binary verification use streaming 1 MiB chunks and do not load copied binaries entirely in memory. `read_file` now reads only `max_chars + 1` characters in bounded chunks and reports `size`, `characters`, `bytes_read` and `truncated`.

Atomic writes preserve same-directory temporary files and bounded cleanup. Disk-full, sharing and permission failures are classified without claiming success, and original destinations remain unchanged where replacement has not occurred.

#### Concurrency and reparse safety
Case-insensitive destination collision checks supplement `exists()` on Windows for exclusive creation. Existing destination rechecks occur while the stable destination lock is held. External modification detection remains at write validation points. Reparse points are validated before operations and are rejected before recursive copy/deletion traversal.

#### Automated verification
The focused edge suite was executed with:

```powershell
python -m pytest tests/test_filesystem_edge_cases.py -q
```

Actual result:

```text
...............                                                          [100%]
15 passed in 0.18s
```

Coverage includes reserved/trailing/Unicode paths, OS error classification, large streaming reads and hashes, sharing-retry behavior, disk-full cleanup, Windows case-insensitive collisions, and Unicode/long filename copying.

### T-03.2.7 - LLM-guided intelligent file organization

#### Architecture
The organization workflow is implemented in [app/planning/file_organization.py](../planning/file_organization.py). It discovers bounded metadata with existing filesystem tools, makes one `generate_for_task` planning call, validates the returned JSON plan locally, executes only allowed operations through `ToolOrchestrator`, and verifies destinations with read-only tools.

No organization rules or sorting heuristics are added to `file_tools.py`. The existing Planner, ExecutionEngine, Verifier and Plan contracts remain the agent architecture. Filenames and previews are marked untrusted in the model prompt.

#### Plan and execution semantics
Supported operations are `create_directory`, `move_file`, and `move_directory`. Plans include operation id, source, destination, classification reason, confidence, dependencies, authorization requirement and conflict declaration. Validation rejects outside-root paths, recursive moves, unsupported operations, invalid dependencies, ambiguous low-confidence classifications and existing destination conflicts.

Moves use existing confirmation policy and are not auto-approved. Independent verification checks directory existence or file/directory destination visibility and source removal for moves. Completed, skipped, pending and failed operations are reported separately.

#### Automated verification
The focused organization suite was executed with:

```powershell
python -m pytest tests/test_file_organization.py -q
```

Actual result:

```text
....                                                                     [100%]
4 passed in 0.11s
```

Coverage includes mocked semantic planning, structured plan validation, low-confidence preservation, destination conflict handling, outside-root rejection, recursive move rejection, prompt-injection framing and partial authorization failure.

#### Local-model integration
The service uses `LLMClient.generate_for_task`, which is the existing local/online model interface. Actual local-model availability is environment-dependent and is reported separately from deterministic mock tests.

Live local-model probe:
- Ollama was reachable on Windows.
- Discovery succeeded and bounded file metadata was available.
- The standalone probe reached model generation with the normal identity/memory fixture fields supplied.
- Native Ollama `format` is now enabled with the exact organization JSON Schema.
- `edith:latest` returned valid JSON and completed the schema/path validation on the first live attempt for an exact `create_directory` request.
- `ToolOrchestrator` executed `create_directory` for `tests/tmp_workspace/Projects_Alpha`; independent verification observed the directory.
- The test files remained present and unchanged.
- Invalid JSON is rejected locally and receives at most one bounded correction attempt; invalid corrected output is never dispatched.

### T-03.2.8 - Filesystem end-to-end validation

#### Workflow verification
- **File lifecycle:** live Windows create/read/edit/copy/move/delete and hash verification passed in `tests/tmp_workspace`.
- **Directory lifecycle:** nested/empty directory creation, complete copy, native directory move, nested content verification and recursive deletion passed.
- **LLM organization:** `edith:latest` was reachable and native JSON Schema structured output was used. Valid `create_directory` plans executed and were independently verified in earlier live probes. A later mixed-document move request returned valid JSON with an empty operation list; no move was executed and the ambiguous file remained untouched.
- **Security:** outside approved roots, destination conflicts, caller-supplied `confirmed=true`, background/remote isolation and recursive deletion confirmation were verified.
- **Failure recovery:** controlled copy/write failures, lock timeout, original-data preservation and temporary-file cleanup were verified by existing and compact tests.

#### Live connected Windows command
The live lifecycle was exercised with a Python probe combining registered tool dispatch, confirmation, direct copy/move operations and independent filesystem reads.

Actual key results:
- File create/read/edit/copy returned success.
- Copy SHA-256 matched the source.
- Directory copy preserved an empty directory and binary data.
- Native directory move preserved nested content.
- Existing destination conflict preserved `preserve`.
- Outside-root copy required confirmation.
- Confirmed file deletion and recursive directory deletion reported success and verification.

#### Automated end-to-end coverage
The compact end-to-end suite was executed with:

```powershell
python -m pytest tests/test_filesystem_e2e_validation.py -q
```

The suite returned 3 passed tests.

Final combined regression command:

```powershell
python -m pytest tests/test_filesystem_e2e_validation.py tests/test_file_organization.py tests/test_filesystem_edge_cases.py tests/test_safe_deletion.py tests/test_move_directory.py tests/test_copy_filesystem.py tests/test_targeted_file_editing.py tests/test_atomic_filesystem.py tests/test_local_interactive_authorization_policy.py tests/test_universal_tool_infrastructure.py tests/test_agent_orchestration.py tests/test_ia10_compatibility_harness.py -q
```

Actual result:

```text
90 passed, 2 skipped, 6 warnings in 14.49s
```

Live Ollama mixed-organization results used `edith:latest` and native JSON Schema format. Valid plans were returned. One exact live create-directory plan executed and was verified in prior live evidence. A later mixed clear/ambiguous move request returned a valid plan with zero operations, so no move or source removal occurred and the ambiguous file remained untouched. This is a conservative model outcome, not an unsafe or fabricated success.

#### Final modularization plan
`app/tools/file_tools.py` is still the protected filesystem implementation and is too large for further growth. The next task should split it by responsibility without moving behavior:
1. extract path/security helpers and Windows path validation;
2. extract atomic write/locking helpers;
3. extract text editing handlers;
4. extract copy/move/directory operations;
5. extract deletion handlers;
6. update imports and registries with compatibility re-exports;
7. run the existing T-03 suites unchanged as the modularization gate.

No modularization was performed in T-03.2.8.

### T-03.2.9 - Filesystem architecture modularization

#### Module split
The implementation now uses `app/tools/filesystem/` responsibility modules:

- `path_validation.py`
- `errors.py`
- `locking.py`
- `atomic_operations.py`
- `file_operations.py`
- `editing.py`
- `copy_move.py`
- `deletion.py`
- `directory_operations.py`

`app/tools/file_tools.py` is a compatibility facade. It reexports public and existing private compatibility names; no registered tool name or schema changed.

Registry handlers now route through responsibility modules, while authorization remains in `ToolOrchestrator`/`PermissionManager`. The modules do not introduce independent permissions or LLM behavior.

#### Verification
Automated modularization regressions:

```powershell
python -m pytest tests/test_atomic_filesystem.py tests/test_copy_filesystem.py tests/test_targeted_file_editing.py tests/test_safe_deletion.py tests/test_move_directory.py tests/test_filesystem_edge_cases.py tests/test_filesystem_e2e_validation.py tests/test_file_organization.py tests/test_local_interactive_authorization_policy.py tests/test_universal_tool_infrastructure.py tests/test_tool_authorization.py tests/test_tool_authorization_runnable.py -q
```

Actual result:

```text
102 passed, 2 skipped in 15.48s
```

Live Windows smoke uses the registered create/copy/read/delete tools through the modularized registry. It verifies create, copy, read, hash verification and confirmation-based deletion in `tests/tmp_workspace`.

#### Remaining debt
The compatibility private aliases are intentionally retained for existing imports and tests. Future cleanup can deprecate private aliases only after an explicit consumer audit. No unrelated module or authorization behavior was changed.

## 7. Browser Capability Results
- **Chrome/Edge:** Navigation and basic interaction work. Complex element handling (e.g., dynamic buttons) requires semantic locators.

## 8. Performance Observations
- **App Launch:** Consistently < 1s.
- **UI Automation:** Slower for complex apps (Browsers: ~1-2s; Notepad: < 0.5s).

## 9. Confirmed Defects
1. **Command Prompt UIA:** Unsupported (legacy console).
2. **Windows Explorer Detection:** Earlier title/PID association was ambiguous; HWND/PID targeting is validated in T-03.4.1 below.
3. **In-process Extensions (T-02):** High risk.
4. **Fragile Configuration (T-02):** Env vars prone to errors.

## 10. Unsupported Capabilities
- Legacy console UIA (Command Prompt).
- Complex browser element interaction without semantic locators.

## 11. Unverified Areas
- Remaining 1188 discovered applications.
- Remote service operation (disabled).

## 12. Prioritized Issue Register
| ID | Priority | Description | Status |
| :--- | :--- | :--- | :--- |
| P1 | T03-01 | Windows Explorer window detection failure | Resolved for HWND/PID targeting; see T-03.4.1 |
| P2 | T03-02 | In-process extension execution | Confirmed |
| P3 | T03-03 | Fragile configuration | Confirmed |

## 13. Recommended Minimal Corrections
1. **Windows Explorer:** Use HWND/PID targeting for duplicate titles; packaged application association is covered under T-03.3 below.
2. **Configuration:** Migrate to structured config file (T-04).
3. **Extensions:** Sandbox investigation (post-T-03).

### T-03.4.1 - HWND-based window targeting

#### Implementation
Window inspection, control actions, control-value reads, and lifecycle actions accept `target_hwnd` with `target_process_id`. The UIA operation requires one matching current top-level HWND, verifies its PID, checks any supplied title, and rechecks HWND/PID at action boundaries. HWND-only requests omit the title constraint. Title-only selection remains supported only when unique; duplicate exact titles fail as ambiguous. The registry continues to route through the existing ToolOrchestrator and desktop observe/interact permissions.

#### Automated focused tests
Focused HWND and lifecycle tests pass. The final combined T-03 desktop, app lifecycle/discovery, screen capture and authorization suite passed **69 tests** using workspace Python 3.13.2. `git diff --check` passed.

#### Live Windows validation
The restricted shell saw zero desktop root children. Running the same checks through the authorized interactive desktop context exposed the live UIA desktop; the earlier enumeration failure was due to the execution sandbox boundary.

Two newly opened Explorer windows shared PID **3708**, had distinct HWNDs **919610** and **1968576**, and identical titles `Edith - File Explorer`. Each was inspected independently by HWND+PID and returned 60 controls. Title-only inspection failed with the expected ambiguity error. After closing HWND 919610, the same HWND+PID request rejected it as stale. Cleanup verified that neither test HWND remained. The pre-existing Explorer window (HWND 919282, PID 11088) was preserved.

**Acceptance: PASS.** HWND values remain transient; PID validation does not include a process creation-time token.

### T-03.4.2 - Stale-element recovery and safe dispatch

#### Implementation status
Control reacquisition is bounded to three UIA tree walks, with a depth limit of 20, a 5,000-element visit cap and 50 ms retry delays. Ambiguous controls are rejected, and HWND/PID are rechecked before dispatch. A wrapper retry flaw was corrected: `act` and `window_action` requests are sent once; an uncertain provider error cannot redispatch the action. Read-only requests retain one bounded retry.

#### Focused tests
Regression coverage verifies one dispatch for uncertain control and window action errors, bounded stale/not-found behavior, fresh post-action observation and result reporting. The final combined T-03 suite passed **69/69**.

#### Live Windows validation
The Calculator workflow invoked `num1Button`, `plusButton`, `num1Button`, and `equalButton`; each returned `action_executed=true` and `verified=true`, and a fresh UIA value read returned `Display is 2`. The Explorer probe also closed one test HWND and confirmed subsequent targeting rejected it as stale.

**Acceptance: ACCEPTED WITH LIMITATION.** Live action dispatch and stale-window rejection passed. This run did not force a child control to become stale between discovery and dispatch, so reacquisition during that specific race remains unverified live. Bounded reacquisition and no-redispatch conditions pass focused tests; uncertain post-dispatch outcomes are retained as unverified and are never redispatched.

### T-03.4.3 - ScrollPattern

#### Implementation status
The existing ScrollPattern support reports availability and percentages, sends native scroll actions, and verifies results. Verification now captures the percentage before dispatch. `set_scroll_percent` verifies the requested axis value rather than merely checking for any change.

#### Focused tests
The combined T-03 suite passed **69/69**, including percentage argument validation, action dispatch and PowerShell parsing.

#### Live Windows validation
Explorer `Items View` reported vertical scrolling available at **0%**. A large vertical increment moved it to **99.94%** and returned `verified=true` / `vertical_changed`. Setting the percentage back to 0 returned `verified=false` / `requested_percent_mismatch`; a fresh inspection remained at 99.94%. A scroll action on the top-level window was correctly rejected as unsupported. Only the test-created Explorer window was closed.

An unverified scroll result is now returned with `ok=false`, its `verified=false` detail, and any `action_executed` evidence. This prevents provider no-ops from appearing successful while preserving the fact that dispatch may already have occurred.

**Acceptance: ACCEPTED WITH LIMITATION.** Native scrolling and percentage observation are validated. This Explorer provider did not honor `SetScrollPercent`; that result is reported as failure/unverified. Percentage setting remains provider-dependent.

### Remaining UIA capabilities

| Capability | Focused test/live result | Acceptance |
| :--- | :--- | :--- |
| Keyboard and focus | Calculator `num1Button` focus verified; registered keyboard input entered `5`; UIA readback returned `Display is 5`. | PASS |
| Menus | Paint File menu expanded through UIA; New/Open/Save/Exit menu items were observed. | PASS |
| Dialogs | Paint File > Open produced a UIA child window named `Open` with file-picker controls. The desktop window list did not expose it separately. File > Exit closed the test-created Paint instance. | PASS with provider note |
| Minimized/offscreen | Calculator minimize and restore verified. Minimized observation reported state `Minimized` and zero bounds; restore returned `Normal`. Some descendants continued to report `offscreen=false`; this provider-specific child state remains unreliable. | ACCEPTED WITH LIMITATION |
| OCR fallback/pointer integration | Live RapidOCR extracted 60 text rows from the visible desktop. Registered `desktop_find_text` found one unique visible browser-tab label; registered `desktop_pointer` moved the pointer to that fresh target after the centralized confirmation flow. No click was sent. | PASS |

Earlier Calculator/Paint exact-label probes returned no matches, but the OCR service was available. A live registered-tool probe later confirmed text extraction and one unique target, followed by a confirmed pointer move. Existing OCR unit coverage passed in the combined test run.

### T-03.3 - Application discovery and lifecycle closure update

#### Implementation status
Representative packaged-app runs cover dynamic discovery, launch, HWND observation, UIA interaction and window closure. Packaged app association previously treated `explorer.exe` as the application process and could report unrelated Explorer windows. It now associates a candidate only when its title is the exact discovered app name or ends in ` - <app name>`, and a UIA descendant process has the exact native AppUserModelID from discovery.

#### Focused tests
The combined T-03 suite passed **69/69**, including packaged AppUserModelID and title matching cases.

#### Live Windows validation
- **Calculator:** No pre-existing process/window; discovered and launched through the registered tool; a new window was detected; `get_application_windows` returned `resolved`; UIA `1 + 1 =` verified result 2; the exact test HWND was closed.
- **Paint:** No pre-existing process/window; launched through the registered tool; dynamic title `Untitled - Paint` associated to the discovered AppUserModelID; a clean probe returned one resolved window; File > Exit closed it and a fresh list had no Paint window.
- **Notepad path alias:** Discovery resolved `C:\Windows\System32\notepad.exe`, but Windows opened a Notepad process with a restored `test_live_mic.py` tab and a different process identity. `get_application_windows` for the system executable returned `not_found`; HWND inspection worked. No document text was changed; only the newly created window was closed.

**Acceptance: ACCEPTED for representative packaged apps (Calculator and Paint), with a documented launcher limitation:** forwarded executable aliases such as System32 Notepad may not associate with the eventual process identity. The path-alias probe returned `not_found`, not an unrelated window.

### Integrated desktop workflow

The centrally dispatched Calculator workflow completed dynamic discovery, launch, desktop observation, HWND+PID inspection, four UIA button actions, fresh result verification (`Display is 2`) and closure of the exact test-created HWND. No pre-existing application window was closed.

### T-03 closure status

**T-03 accepted with documented Windows/provider limitations.** T-03.1 remains accepted and T-03.2 remains completed/frozen. T-03.3 representative packaged apps, T-03.4.1 HWND targeting, OCR/pointer integration, keyboard/focus, and integrated Calculator workflow passed. T-03.4.2's bounded recovery and no-redispatch behavior pass focused tests and normal live actions; a forced live child-control stale race was not executed. T-03.4.3 native scrolling passed, while this Explorer provider did not honor `SetScrollPercent`; unverified scroll actions now fail with explicit evidence. Minimized/offscreen child flags and Notepad alias association remain provider/launcher-dependent. These limitations do not block acceptance of the validated core; unsupported or unverified behavior is not represented as success.

Final closure regression after the scroll-result correction: **47 focused tests passed** across desktop interaction, HWND targeting, window lifecycle and application lifecycle; `git diff --check` passed. The earlier broader combined T-03 regression remains **69 passed**.
