"""Structured, prompt-free evaluation result persistence."""

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path


class EvaluationResultStore:
    def __init__(self, root="data/evaluations"):
        self.root = Path(root)

    def save(self, result: dict) -> Path:
        self.root.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        destination = self.root / f"{result.get('evaluation', 'evaluation')}_{stamp}_{uuid.uuid4().hex[:8]}.json"
        temporary = destination.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temporary, destination)
        finally:
            if temporary.exists():
                temporary.unlink()
        return destination
