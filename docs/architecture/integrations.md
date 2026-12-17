# Integration Framework

## Contract and registration

`IntegrationConnector` defines a host-owned connector identity/version and `connect`, `health_check`, `disconnect`, and `tool_specs` lifecycle. `IntegrationManager` requires the same `ToolRegistry` instance used by `ToolOrchestrator`, plus an explicit host approval validator. It rejects unapproved connectors, invalid identifiers, empty or oversized operation lists, duplicate names and invalid `ToolSpec` contracts.

Each declared operation is registered under `integration.<integration-id>.<operation>`. The manager preserves the operation schema and risk and adds an operation-specific permission scope (`integration.<id>.<operation>`). Calls use the existing orchestrator for argument validation, scope checks, risk policy, confirmation, events, cancellation and normalized results. A connector cannot grant its own scopes or call the dispatcher on a model's behalf.

## Availability and lifecycle

An approved connector must connect before its operations become visible. A failed health check marks all its registered operations unavailable. Unregistering removes operations from the shared registry and calls the connector's disconnect hook. Consumers should not retry non-idempotent operations automatically. Connector implementations own bounded network timeouts, response validation, secret references, idempotency and safe disconnect behavior.

## Credentials, offline mode and MCP

The framework does not accept secret values through tool schemas or persist credentials. Connectors should resolve host-managed credential references internally and avoid returning secrets in tool outputs or logs. A general Windows credential vault is not implemented. Local functionality remains independent of connector availability.

`MCPBridge` remains closed for arbitrary process launch and direct MCP tool calls. This connector foundation does not yet implement MCP handshake/transport, executable allowlisting or server identity verification. Enabling those paths requires a separately reviewed connector that validates the remote schema, binds every operation to host-owned risk/scopes and dispatches only through this manager's shared registry/orchestrator. No MCP server is automatically launched.

## Verification limits

`tests/test_integrations.py` uses in-memory fake connectors to verify approval, central dispatch, per-operation scopes, health state and revocation. These tests do not establish connectivity to a real service, secure credential storage, MCP interoperability or remote access.
