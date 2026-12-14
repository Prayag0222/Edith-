import json
import logging
import os
import importlib.util
from pathlib import Path
from typing import Dict, Any, Optional, List

from app.extensions.core.base import BaseExtension

logger = logging.getLogger(__name__)

class ExtensionManager:
    def __init__(self, extensions_dir: str, registry_file: str, permission_manager=None):
        self.extensions_dir = Path(extensions_dir)
        self.registry_file = Path(registry_file)
        self.registry: Dict[str, Any] = {}
        self.loaded_extensions: Dict[str, BaseExtension] = {}
        self.permission_manager = permission_manager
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
                with open(manifest_path, 'r') as f:
                    manifest = json.load(f)
                if self._validate_manifest(manifest):
                    extension_id = manifest['id']
                    discovered_extensions[extension_id] = {
                        "manifest": manifest,
                        "path": str(manifest_path.parent),
                        "enabled": manifest.get("enabled", False)
                    }
            except Exception as e:
                logger.error(f"Failed to load manifest at {manifest_path}: {e}")
        return discovered_extensions

    def _validate_manifest(self, manifest: Dict[str, Any]) -> bool:
        """Validates the extension manifest structure."""
        required_fields = ["id", "name", "version", "type"]

        # Permissions validation
        if "permissions" in manifest:
            if not isinstance(manifest["permissions"], list):
                return False
            # Verify no self-granted permissions that are forbidden (simplified check)
            forbidden_permissions = ["ALL", "ROOT"]
            if any(p in forbidden_permissions for p in manifest["permissions"]):
                return False

        return all(field in manifest for field in required_fields)

    def _check_permissions(self, manifest: Dict[str, Any]) -> bool:
        """Check if requested permissions are authorized."""
        requested_perms = manifest.get("permissions", [])
        if not requested_perms:
            return True

        # Stub: check against an allowed list of permissions
        allowed_perms = {"files.read", "browser.search"}
        return all(p in allowed_perms for p in requested_perms)

    def register_extension(self, extension_id: str, manifest: Dict[str, Any], path: str):
        """Registers a validated extension into the authoritative registry."""
        if extension_id in self.registry:
            logger.warning(f"Extension {extension_id} is already registered.")
            return False

        # Enforce permission validation
        if not self._check_permissions(manifest):
            logger.error(f"Extension {extension_id} requested unauthorized permissions.")
            return False

        self.registry[extension_id] = {
            "manifest": manifest,
            "path": path,
            "enabled": False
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

    def enable_extension(self, extension_id: str) -> bool:
        """Enables a registered extension."""
        if extension_id not in self.registry:
            logger.error(f"Extension {extension_id} is not registered.")
            return False

        self.registry[extension_id]["enabled"] = True
        self._save_registry()
        logger.info(f"Enabled extension: {extension_id}")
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
