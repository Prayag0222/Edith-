import json
import logging
import os
import importlib.util
import hashlib
import re
from pathlib import Path
from typing import Dict, Any, Optional, List

from app.extensions.core.base import BaseExtension

logger = logging.getLogger(__name__)

class ExtensionManager:
    def __init__(self, extensions_dir: str, registry_file: str, permission_manager=None,
                 activation_authorizer=None):
        self.extensions_dir = Path(extensions_dir)
        self.registry_file = Path(registry_file)
        self.registry: Dict[str, Any] = {}
        self.loaded_extensions: Dict[str, BaseExtension] = {}
        self.permission_manager = permission_manager
        # Only host UI/control code may provide this callback. Manifests never
        # authorize their own capabilities.
        self.activation_authorizer = activation_authorizer
        self._load_registry()

    def _load_registry(self):
        if self.registry_file.exists():
            try:
                with open(self.registry_file, 'r') as f:
                    self.registry = json.load(f)
            except json.JSONDecodeError:
                logger.error("Registry file is corrupted. Initializing empty.")
                self.registry = {}
        else:
            self.registry = {}

    def _save_registry(self):
        with open(self.registry_file, 'w') as f:
            json.dump(self.registry, f, indent=4)

    def discover_extensions(self) -> Dict[str, Any]:
        """Discovers valid extension manifests."""
        discovered_extensions = {}
        for manifest_path in self.extensions_dir.glob("**/manifest.json"):
            try:
                if manifest_path.stat().st_size > 64 * 1024:
                    raise ValueError("Manifest exceeds 64 KiB")
                with open(manifest_path, 'r', encoding="utf-8") as f:
                    manifest = json.load(f)
                if self._validate_manifest(manifest):
                    extension_id = manifest['id']
                    discovered_extensions[extension_id] = {
                        "manifest": manifest,
                        "path": str(manifest_path.parent),
                        "enabled": False
                    }
            except Exception as e:
                logger.error(f"Failed to load manifest at {manifest_path}: {e}")
        return discovered_extensions

    def _validate_manifest(self, manifest: Dict[str, Any]) -> bool:
        """Validates the extension manifest structure."""
        if not isinstance(manifest, dict):
            return False
        required = {"id", "name", "version", "type"}
        allowed = required | {"permissions", "capabilities", "api_version", "description"}
        if not required.issubset(manifest) or set(manifest) - allowed:
            return False
        if not isinstance(manifest["id"], str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,63}", manifest["id"]):
            return False
        if any(not isinstance(manifest[field], str) or not manifest[field].strip() or len(manifest[field]) > 256
               for field in ("name", "version", "type")):
            return False
        if manifest["type"] not in {"skill", "tool", "integration"}:
            return False
        if manifest.get("api_version", "1") != "1":
            return False
        for field in ("permissions", "capabilities"):
            values = manifest.get(field, [])
            if not isinstance(values, list) or len(values) > 64 or any(
                not isinstance(item, str) or not re.fullmatch(r"[A-Za-z0-9_.:-]{1,128}", item)
                for item in values
            ):
                return False
        description = manifest.get("description", "")
        return isinstance(description, str) and len(description) <= 2048

    def _check_permissions(self, manifest: Dict[str, Any]) -> bool:
        """Check if requested permissions are authorized."""
        requested_perms = manifest.get("permissions", [])
        if not requested_perms:
            return True

        # A request is metadata, never a grant. Activation requires the
        # separately injected host approval callback.
        return isinstance(requested_perms, list) and all(
            isinstance(item, str) and bool(item.strip()) for item in requested_perms
        )

    def register_extension(self, extension_id: str, manifest: Dict[str, Any], path: str):
        """Registers a validated extension into the authoritative registry."""
        if extension_id in self.registry:
            logger.warning(f"Extension {extension_id} is already registered.")
            return False

        # Enforce permission validation
        if not self._check_permissions(manifest):
            logger.error(f"Extension {extension_id} requested unauthorized permissions.")
            return False

        if extension_id != manifest.get("id") or not self._validate_manifest(manifest):
            return False
        try:
            resolved_path = Path(path).resolve(strict=True)
            resolved_path.relative_to(self.extensions_dir.resolve())
        except (OSError, ValueError, RuntimeError):
            return False
        entry = resolved_path / "main.py"
        digest = hashlib.sha256(entry.read_bytes()).hexdigest() if entry.is_file() else None
        manifest_digest = hashlib.sha256(json.dumps(manifest, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.registry[extension_id] = {
            "manifest": manifest,
            "path": str(resolved_path),
            "enabled": False,
            "main_sha256": digest,
            "manifest_sha256": manifest_digest,
        }
        self._save_registry()
        logger.info(f"Registered extension: {extension_id}")
        return True

    def load_extension(self, extension_id: str) -> Optional[BaseExtension]:
        """Dynamically loads the extension module."""
        if extension_id not in self.registry:
            logger.error(f"Extension {extension_id} is not registered.")
            return None

        extension_info = self.registry[extension_id]
        if not extension_info.get("enabled", False):
            logger.error(f"Extension {extension_id} is not enabled.")
            return None

        manifest = extension_info["manifest"]
        extension_path = Path(extension_info["path"])

        # Security check before execution
        if not self._check_permissions(manifest):
            logger.error(f"Extension {extension_id} denied execution due to permission policy.")
            return None

        if not self._host_approved(extension_id, manifest):
            logger.error("Extension %s has no current host approval.", extension_id)
            return None

        if not self._integrity_matches(extension_info):
            logger.error("Extension %s changed after host registration.", extension_id)
            return None

        try:
            module_path = extension_path / "main.py"
            if not module_path.exists():
                logger.error(f"Main entry point not found for {extension_id}")
                return None

            spec = importlib.util.spec_from_file_location(f"extensions.{extension_id}", str(module_path))
            if spec is None or spec.loader is None:
                logger.error(f"Failed to create spec for {extension_id}")
                return None
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)

            extension_class = getattr(module, "Extension", None)
            if not extension_class:
                logger.error(f"No Extension class found for {extension_id}")
                return None

            # Instantiate with permission manager for runtime enforcement
            instance = extension_class(manifest, permission_manager=self.permission_manager)
            instance.initialize()
            self.loaded_extensions[extension_id] = instance
            logger.info(f"Loaded extension: {extension_id}")
            return instance
        except Exception as e:
            logger.error(f"Failed to load extension {extension_id}: {e}")
            return None

    def _host_approved(self, extension_id, manifest):
        if not callable(self.activation_authorizer):
            return False
        try:
            return self.activation_authorizer(extension_id, dict(manifest)) is True
        except Exception:
            logger.exception("Extension approval check failed")
            return False

    @staticmethod
    def _integrity_matches(info):
        try:
            manifest_digest = hashlib.sha256(json.dumps(
                info["manifest"], sort_keys=True, separators=(",", ":")
            ).encode()).hexdigest()
            if manifest_digest != info.get("manifest_sha256"):
                return False
            main_file = Path(info["path"]) / "main.py"
            expected = info.get("main_sha256")
            if expected is None:
                return not main_file.exists()
            return main_file.is_file() and hashlib.sha256(main_file.read_bytes()).hexdigest() == expected
        except (OSError, TypeError, ValueError, KeyError):
            return False

    def enable_extension(self, extension_id: str) -> bool:
        """Enables a registered extension."""
        if extension_id not in self.registry:
            logger.error(f"Extension {extension_id} is not registered.")
            return False

        info = self.registry[extension_id]
        if not self._validate_manifest(info.get("manifest", {})) or not self._integrity_matches(info):
            logger.error("Extension %s failed manifest or integrity validation.", extension_id)
            return False
        if not self._host_approved(extension_id, info["manifest"]):
            logger.error("Extension %s requires explicit host approval.", extension_id)
            return False

        self.registry[extension_id]["enabled"] = True
        self._save_registry()
        logger.info(f"Enabled extension: {extension_id}")
        return True

    def revoke_extension(self, extension_id: str) -> bool:
        """Disable, stop and unregister an extension from the host registry."""
        info = self.registry.get(extension_id)
        if info is None:
            return False
        instance = self.loaded_extensions.pop(extension_id, None)
        if instance is not None:
            try:
                instance.shutdown()
            except Exception:
                logger.exception("Extension shutdown failed during revocation")
        del self.registry[extension_id]
        self._save_registry()
        return True

    def check_capability_gap(self, required_capability: str, current_tools: List[str]) -> bool:
        """Detects if a requested capability is missing."""
        return required_capability not in current_tools

    def get_capability_list(self) -> List[str]:
        """Returns all capabilities from enabled extensions."""
        capabilities = []
        for info in self.registry.values():
            if info.get("enabled"):
                capabilities.extend(info["manifest"].get("capabilities", []))
        return capabilities

    def propose_skill(self, capability: str) -> Dict[str, Any]:
        """Produces a proposed declarative skill definition."""
        return {
            "id": f"proposed-{capability.replace(' ', '-').lower()}",
            "name": f"Skill for {capability}",
            "version": "0.1.0",
            "type": "skill",
            "capability": capability,
            "permissions": [],
            "enabled": False
        }
