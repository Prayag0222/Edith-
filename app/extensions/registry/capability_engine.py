from typing import Dict, Any, List

class CapabilityDiscoveryEngine:
    def __init__(self, tool_registry: Any, extension_manager: Any):
        self.tool_registry = tool_registry
        self.extension_manager = extension_manager

    def get_all_capabilities(self) -> List[str]:
        """Returns all capabilities from existing tools and extensions."""
        capabilities = []

        # Existing tools
        # Prefix tools with 'tool:' to distinguish them
        schemas = self.tool_registry.schemas("")
        for name in schemas:
            capabilities.append(f"tool:{name}")

        # Extensions
        capabilities.extend(self.extension_manager.get_capability_list())

        return capabilities

    def check_capability_exists(self, capability: str) -> bool:
        """Checks if a capability is available."""
        return capability in self.get_all_capabilities()

    def identify_missing_capability(self, required_capability: str) -> bool:
        """Checks if a capability is missing."""
        return not self.check_capability_exists(required_capability)
