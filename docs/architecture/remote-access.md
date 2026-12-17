# Optional Remote Access

## Service boundary

`RemoteAccessService` provides device enrollment, session authentication, expiry, revocation and a bounded request dispatcher. It does not start during import or application startup. `start_https()` requires an explicit host-supplied `ssl.SSLContext` (TLS 1.2 or newer); default binding is loopback. Binding beyond loopback requires an explicit host-code flag. A deployment must provide valid certificate/key configuration and network controls before exposing the service.

Enrollment is host-approved through an injected callback. The host displays and securely transfers a device credential once; the credential remains valid until device revocation. Authentication creates a random session token with bounded expiry. Requests have a JSON byte limit, HMAC signature, monotonically increasing sequence, unique request ID, and session/device revocation checks. Secrets are not logged. Sessions are in-memory, so restart revokes them.

## Remote capabilities and authorization

The host supplies an exact tool allowlist. A device also needs its own `remote.<tool_name>` enrollment scope. The selected tool must still be registered, available and classified read-only. The service then dispatches through the existing `ToolOrchestrator` with origin `remote`, whose `PermissionManager` independently requires a host-configured remote scope. Remote access does not inherit local interactive or background grants. No remote arbitrary command, package operation, filesystem mutation or desktop interaction is exposed by this initial gateway.

The service supports a host-provided status callback. Status output must be curated by the host to avoid exposing private process, application, provider or credential data. User content and tool outputs remain bounded by existing tool contracts.

## Transport and operational limits

The optional standard-library HTTPS server exposes only `POST /v1/auth` and `POST /v1/request`; no listener is created by default. The host must supply trusted TLS certificate configuration, firewall/network exposure policy, and user-facing device enrollment/revocation controls. There is no relay, mobile application, certificate provisioning flow, persistent device database, mutual TLS, or unattended write access. The local VESPER application continues to work offline.

## Verification

`tests/test_remote_access.py` uses local in-memory tools and verifies loopback HTTPS listener startup/shutdown with a supplied TLS context. It covers host approval, authentication, signatures, replay, allowlisting, shared executor dispatch, expiry, revocation and TLS-required startup. It does not perform an HTTPS client handshake, test an external device, internet reachability, production certificate trust, firewall configuration or live remote computer control.
