# IA-10 Operational Lifecycle and Diagnostics

## Startup and shutdown

The desktop application owns background resources through `ExitStack`. The system monitor now receives a stop event, waits interruptibly between bounded sampling cycles, logs and recovers from one failed sample, and is joined during cleanup. Explicit application shutdown signals the monitor before lifecycle/UI teardown. Existing memory, experience and proactive workers retain their own close/join procedures.

Optional integrations are owned by `IntegrationManager`; `health_snapshot()` checks each registered connector, while `close()` unregisters its tools and disconnects it. The optional remote service is not created or started by default. Its health snapshot reports only listener state and bounded device/session counts; `close()` stops HTTPS and clears all in-memory sessions and enrollments. A host that opts into either service must register its close operation with its lifecycle owner.

## Diagnostics and privacy

Tool events include bounded authorization outcome, execution origin, registered risk and policy version, without call arguments or tool output. Integration and remote health methods return availability/state metadata only. Provider health remains in the existing `RuntimeState` store. Operational failures log exception types/stack context but must not include credentials, screenshots, OCR, file content or request bodies.

## Limits

Integration and remote service instances are not wired into application startup. Remote devices, sessions and TLS listener state are process-local and disappear at restart. There is no persistent remote enrollment database, service watchdog, Windows service deployment, external health endpoint, or central log retention policy. The application remains local-first; optional network services are host-managed and disabled unless explicitly constructed and started.
