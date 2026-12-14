# Phase 3C: Runtime & System Awareness

## Purpose
This phase enhances VESPER's operational awareness by integrating system-level monitoring (CPU/RAM usage) and extension/capability status into the authoritative runtime state. This allows VESPER to provide accurate, structured information about its environment.

## Architecture
- **State Authority:** `app.core.runtime_state.runtime_state` (Singleton) now holds not only inference state but also system-level awareness.
- **Monitoring:** A background thread (`EDITH-System-Monitor` in `app/main.py`) periodically updates system resource usage (via `psutil`) and extension status.
- **Reporting:** `runtime_state.describe()` provides a comprehensive snapshot, including:
    - Active model & provider status (from Phase 3B).
    - Provider health (from Phase 3B).
    - System resources (CPU%, Memory%).
    - Extension status (active/inactive).

## Components
- `app.core.runtime_state.RuntimeStateManager`: Updated to hold `system_resource_status` and `extension_status`.
- `app.main.py`: New `system_monitor` thread that updates `runtime_state`.

## Data Flow
1. `main()` initializes the system monitor.
2. `system_monitor` periodically queries `psutil` and iterates through `extension_manager.extensions`.
3. `system_monitor` updates `runtime_state` via `update_resource_status` and `update_extension_status`.
4. The assistant or UI accesses this via `runtime_state.describe()`.

## Public Interfaces
- `runtime_state.describe()`: Returns a comprehensive runtime snapshot.
- `runtime_state.update_resource_status(cpu, mem)`: Updates system resource status.
- `runtime_state.update_extension_status(ext_id, status)`: Updates extension status.

## Error Handling
- The monitor thread is daemonized and handles failures gracefully within its loop.
- Resource monitoring uses `psutil` which is standard. If monitoring fails, `runtime_state` remains with its last known status.

## Testing
- Automated tests verify `runtime_state` accurately records updated resources and extension statuses.
- Regression tests ensure core model management functionality (Phase 3B) is preserved.
