from abc import ABC, abstractmethod
from typing import Dict, Any

class BaseExtension(ABC):
    def __init__(self, manifest: Dict[str, Any], permission_manager=None):
        self.manifest = manifest
        self.id = manifest["id"]
        self.enabled = False
        # Runtime permission checks remain host-owned; extensions receive the
        # manager as a constrained service, never as a source of new grants.
        self.permission_manager = permission_manager

    @abstractmethod
    def initialize(self):
        """Perform initialization tasks."""
        pass

    @abstractmethod
    def shutdown(self):
        """Perform cleanup tasks."""
        pass
