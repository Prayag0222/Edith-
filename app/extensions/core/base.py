from abc import ABC, abstractmethod
from typing import Dict, Any

class BaseExtension(ABC):
    def __init__(self, manifest: Dict[str, Any]):
        self.manifest = manifest
        self.id = manifest["id"]
        self.enabled = False

    @abstractmethod
    def initialize(self):
        """Perform initialization tasks."""
        pass

    @abstractmethod
    def shutdown(self):
        """Perform cleanup tasks."""
        pass
