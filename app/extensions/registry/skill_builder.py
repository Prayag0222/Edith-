import json
from pathlib import Path
from typing import Dict, Any, Optional

class SkillBuilder:
    def __init__(self, extensions_dir: str, llm_client=None):
        self.extensions_dir = Path(extensions_dir)
        self.llm_client = llm_client

    def generate_skill(self, capability: str, instructions: str) -> Dict[str, Any]:
        """Generates a declarative skill definition, optionally using LLM."""
        if self.llm_client:
            # Placeholder for actual LLM call to refine instructions/description
            refined_instructions = f"Refined instructions for {capability}: {instructions}"
        else:
            refined_instructions = instructions

        return {
            "id": f"skill-{capability.replace(' ', '-').lower()}",
            "name": f"{capability.capitalize()} Skill",
            "version": "1.0.0",
            "type": "skill",
            "description": f"Provides capability: {capability}",
            "capabilities": [capability],
            "permissions": [],
            "instructions": refined_instructions,
            "enabled": False
        }

    def save_skill(self, skill_definition: Dict[str, Any]):
        """Saves the declarative skill definition."""
        skill_dir = self.extensions_dir / "skills" / skill_definition["id"]
        skill_dir.mkdir(parents=True, exist_ok=True)

        with open(skill_dir / "manifest.json", "w") as f:
            json.dump(skill_definition, f, indent=4)

        return str(skill_dir)
