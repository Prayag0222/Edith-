# Extension Security

## Discovery and activation

`ExtensionManager` treats discovered manifests as untrusted metadata. Discovery validates a bounded JSON manifest and always reports discovered extensions as disabled. Registration requires the manifest identifier to match the requested identifier and the resolved extension directory to remain under the configured extension root. Registration records the manifest digest and, when present, the `main.py` digest.

Registration is not approval. `enable_extension()` and `load_extension()` fail closed unless the host injected an `activation_authorizer` callback and it explicitly approves the extension and its declared permissions. A manifest permission list is a request only; it cannot grant itself access. The application currently supplies no activation callback, so extensions remain inactive until a host-controlled approval flow is provided.

Before activation and loading, the manager revalidates manifest shape and checks the stored digests. `revoke_extension()` removes it from the registry, disables its exposure and calls its shutdown hook if loaded. These checks detect changes after host registration; they do not establish publisher identity or prove that source is safe.

## Manifest contract

Required fields are `id`, `name`, `version`, and `type`. Supported types are `skill`, `tool`, and `integration`; optional fields are bounded `permissions`, `capabilities`, `api_version` (currently `1`), and `description`. Unknown fields, invalid identifiers, oversized manifests, malformed permission/capability lists, and unsupported API versions are rejected. Discovery never executes extension code.

## Runtime and limitations

Python extensions are imported in-process with the VESPER user's privileges. Hash checks are integrity checks against the registered bytes, not a sandbox, code audit, digital signature, or supply-chain trust mechanism. Do not activate untrusted extension code. A production approval callback must be host-controlled, present the exact identity/version/digest/permissions, and require an explicit user or administrator decision. Permission manager access supplied to an extension is not permission-grant authority. Remote installation, automatic updates, signature verification, and OS process isolation are not implemented.

Focused tests cover manifest validation, fail-closed activation, explicit host approval, load, and tamper detection. They use temporary local extension directories and do not claim sandboxing or publisher verification.
