# Phase 3B: Runtime State & System Awareness

## Overview
Phase 3B established one authoritative, thread-safe runtime-state owner and
made the LLM/model layer report *verified* facts about itself instead of
guesses. The work is additive to the existing explicit model management: no
provider onboarding, no automatic failover, no redesign of memory, voice or
conversation.

## State Ownership

`app/core/runtime_state.py` owns `RuntimeStateManager` and exposes the
process-wide singleton `runtime_state`. This is the **only** object that holds
the active model, the previous model, the inventory and provider health.

| Consumer | How it reaches the state |
| :--- | :--- |
| `ModelManager` (`app/llm/model_manager.py`) | constructor defaults to the singleton |
| `OllamaClient` (`app/llm/client.py`) | through `model_manager.state`, which **is** the singleton |
| `VesperAssistant` (`app/core/assistant.py`) | imports `runtime_state` directly |

Split authority is now prevented structurally: passing a *different*
`RuntimeStateManager` into `ModelManager(...)` raises `ValueError` unless the
caller explicitly opted in with `allow_injected_state=True`. That flag exists
for unit tests that need an isolated instance; production code never passes
state at all, so the singleton cannot be bypassed by accident.

`tests/test_phase_3b_runtime_state.py` proves identity with `assertIs` across
all three consumers.

## Model State Semantics

`ModelDescriptor` separates five statuses that were previously conflated:

| Field | Meaning | Who sets it |
| :--- | :--- | :--- |
| `configured` | Present in settings (env vars / defaults) | `_discover_inventory` |
| `installed` | Local model files present **for Ollama only** | Ollama `/api/tags` probe |
| `authenticated` | Credentials acknowledged by a cloud provider | cloud `/models` probe (2xx) |
| `reachable` | Provider endpoint answered | any probe, any HTTP status |
| `inference_verified` | A real inference request succeeded | `note_inference_result` |

Two rules follow from the earlier audit:

- **Cloud credentials never imply `installed`.** A Groq/Gemini model is not
  local model files, so `installed` stays `False` for cloud providers. Root
  cause of the old bug: `_discover_inventory` used to hard-code
  `installed=True` when credentials existed.
- **`reachable` is not `available`.** A 401/403 means the endpoint answered
  (`reachable=True`) but the credential was rejected (`authenticated=False`),
  and the switch is refused. Previously a rejected credential was reported as
  an unreachable provider.

`describe()` (`RuntimeStateManager.describe()`) returns a structured snapshot
of all of the above plus provider health, and is the single interface status
question use.

## Provider Health

`ProviderHealth` records, per provider, reachability, last probe time and
outcome, last successful inference, and a consecutive-failure counter. Entries
are in-memory only — there is no persistence and no secret is ever stored;
`last_probe_error` holds an exception class name or `HTTP <code>`, nothing else.

## Switching Lifecycle

`ModelManager.switch(request)` is serialized by an internal reentrant lock so
two concurrent switches cannot interleave into a half-applied state. The order is:

1. **Resolve** the request against the inventory. A miss returns
   `stage="resolve"` and changes nothing.
2. **Re-check** whether the target is already active.
3. **Verify** the target with a *fresh* probe. A failure returns
   `stage="verify"` and changes nothing — the active model stays put.
4. **Promote** atomically inside `RuntimeStateManager.set_active`, which
   records the previous model under the state lock.

Only step 4 mutates state, and only after a positive verification, so a failed
switch never advertises the target as active and the previous working model is
always preserved.

Inference outcomes are recorded by the LLM client *after* execution, through
`note_inference_result`, which only sets `inference_verified` (and provider
health) — it never moves the active model.

## Locking Rules

- `RuntimeStateManager._lock` is a single `threading.RLock` guarding every
  read and write of `active`, `previous`, `inventory` and `provider_health`.
- `ModelManager._switch_lock` serializes switch decisions only.
- **Neither lock is ever held during network I/O.** Probes run to completion,
  then call `note_probe_result`, which takes the state lock only for the
  in-memory update. `test_switch_lock_is_not_held_during_probe` asserts the
  switch lock is acquirable by another thread while a probe is in flight.

## Extension & Capability Integration

`app/main.py` instantiates `ExtensionManager` and `CapabilityDiscoveryEngine`
once at startup and injects them into `VesperAssistant`, alongside the existing
tool registry. This is wiring of the Phase 2 components into the live
application, not a duplicate registry: the extension registry file remains
single-owner (`ExtensionManager.registry`), and the runtime now asks it for
capabilities rather than the two systems drifting apart.

## Testing

`tests/test_phase_3b_runtime_state.py` — 16 tests, all passing:

- State identity across manager, client and assistant (`assertIs`).
- Refusal of an injected state without the opt-in flag.
- `installed` requires a local probe; cloud credentials never imply `installed`.
- Successful switch, unreachable switch, unresolvable switch, and
  previous-model preservation in each case.
- Probe lock behaviour (switch lock not held during I/O).
- Concurrent switches ending in a consistent, in-inventory active model.
- Concurrent readers/writers producing no contradictions and no exceptions.
- Provider health: failure counting and reset.

Network and inference are mocked throughout; no request leaves the process.

## Limitations & Known Gaps

These are stated so they are not mistaken for capabilities:

1. **Cloud reachability probes are not inference verification.** A cloud
   `/models` listing returning 2xx marks `authenticated`/`reachable`, not
   `inference_verified`. Only `note_inference_result` (called by the LLM client)
   can set the latter.
2. **Cloud `installed` is never set.** There is no local installation to check;
   the field is reserved for Ollama.
3. **Provider health is process-local and unpersisted.** Restart clears it.
4. **Extension permission checks are still Phase 2 stubs.** `ExtensionManager`
   integration only wires discovery; `_check_permissions` remains a hard-coded
   allowlist and dynamic extension loading still executes code in-process.
5. **`describe()` is not yet consumed by the system prompt.** `runtime_context()`
   still feeds the LLM; `describe()` is available for status reporting but
   nothing calls it in the request path yet.
6. **A successful switch is not inference-verified.** Switching relies on a
   reachability probe; the first failed request on the new model is visible in
   provider health but does not roll back automatically (no failover — that is
   Phase 5).
7. **The `_probe_cache` in `ModelManager` (5 s TTL) is only read by
   `describe_available`.** Switches always use `fresh=True`, so a cached
   unreachable verdict can never gate a switch.