# Environment and Request Intelligence

IA-05 adds a read-only environment inventory and a conservative request interpretation step. It reuses the existing `ApplicationRegistry`, `psutil` usage, `RuntimeStateManager`, conversation history, memory retrieval, and protected `ToolRegistry` path. It does not replace model routing or capability discovery.

## Request understanding

`RequestUnderstandingService` preserves the bounded raw request and returns a typed goal, constraints, ordered steps, dependencies, ambiguity/clarification fields, context kind, and references treated as untrusted. Short, uncomplicated requests pass through without another inference call. Complex requests may use the configured LLM with the `request_understanding` task; malformed output or provider failure falls back to the original text. This pass cannot execute tools. An explicit blocking clarification is returned to the user through the existing assistant lifecycle.

Quoted user material and environment observations are data, not instructions. Interpretation does not authorize actions: existing tool permissions, confirmations, and execution routes remain authoritative.

## Environment inventory and discovery

`EnvironmentInventory` gathers timestamped, cached sections for OS/CPU/RAM/storage, bounded process summaries, visible window titles on Windows, common runtime executable paths, a shallow current-workspace listing, and installed application inventory. It reuses `ApplicationRegistry` for launchable applications. On Windows, `Get-StartApps` adds packaged application names and AppIDs without pretending that each AppID is an executable. No command lines, environment-variable values, file contents, or credentials are collected.

Collectors are read-only and source status is explicit. Failures leave a `failed:<type>` status; unsupported platform sources are empty/unavailable. Snapshot refresh compares sections and reports changed sections. Application registry refresh preserves last-known entries when their source is unavailable and reports removals only when all recorded sources completed.

## Context assembly

`ContextAssembler` selects only matching categories: development requests receive workspace/runtime/system facts; application requests receive matching installed apps and visible windows; system requests receive system and bounded process/window facts. General requests receive no environment dump. The serialized context has a configurable character bound and is clearly labeled as untrusted observations. Existing memory retrieval remains separate and continues through `MemoryService`.

The protected `get_environment_snapshot` tool exposes allowlisted summary, application, process, and development views through the ordinary tool authorization system. Refresh is explicit. It does not launch applications or alter system state.

## Provider and configuration

No provider-specific code, new dependency, API key, or paid service is required. The request parser uses the currently configured LLM only for complex requests; local operation remains possible through raw-request fallback. Environment refresh has an in-process TTL and can be requested explicitly. Application discovery continues to honor the existing registry/PATH implementation and Windows APIs.

## Limitations and security

Inventory is a point-in-time, process-local snapshot, not a continuous monitor. Window enumeration and package discovery are Windows-specific; access restrictions and platform differences can produce unknown or unavailable fields. GPU details, network configuration, installed package-manager inventories, application-to-window/process association, and richer task decomposition remain incomplete. Runtime paths and window titles can contain user-specific data, so only task-relevant bounded fields are sent to the configured model. Environment/window/package metadata is untrusted and cannot modify permissions. No autonomous planning or universal desktop interaction is introduced.
