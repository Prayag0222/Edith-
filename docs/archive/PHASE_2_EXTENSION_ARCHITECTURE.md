# Phase 2 Extension Architecture

## Protected Core
The protected core owns critical functionality:
- Assistant identity and personality.
- Memory system and persistence.
- Voice system and lifecycle.
- LLM orchestration and runtime.
- Security and permission enforcement.
- Extension Manager.
- Application lifecycle and core configuration.

## Expandable Extensions
Create a clearly separated extension area:
- `app/extensions/skills/`
- `app/extensions/manifests/`
- `app/extensions/registry/`

## Extension Manager
The `ExtensionManager` (`app/extensions/registry/manager.py`) is responsible for discovery, validation, registration, and lifecycle management of extensions.

## Manifest Schema
Structure of `manifest.json`:
```json
{
  "id": "skill-id",
  "name": "Skill Name",
  "version": "1.0.0",
  "type": "skill",
  "description": "Short description",
  "author": "Author",
  "capabilities": [],
  "permissions": [],
  "enabled": false
}
```

## Security
- Extensions cannot modify protected core files.
- Extensions must be validated via the Extension Manager.
- Unknown capabilities are rejected.
- Invalid manifests are rejected.
