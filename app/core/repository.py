"""
ExperienceRepository for VESPER learning.
Stores and retrieves interaction traces.
"""

import json
import logging
import uuid
from typing import List, Optional
from pathlib import Path
from app.core.learning import Trace
from app.core.events import Event, EventType, event_bus

logger = logging.getLogger(__name__)

class ExperienceRepository:
    def __init__(self, storage_path: str = "D:/Edith/data/experiences/"):
        self.storage_path = Path(storage_path)
        self.storage_path.mkdir(parents=True, exist_ok=True)
        logger.info(f"Experience Repository initialized at {self.storage_path}")

    def save_trace(self, trace: Trace):
        filename = self.storage_path / f"trace_{int(trace.timestamp * 1_000_000)}_{uuid.uuid4().hex[:8]}.json"
        with open(filename, 'w') as f:
            json.dump(trace.__dict__, f, indent=4)
        logger.info(f"Saved trace to {filename}")

    def load_traces(self) -> List[Trace]:
        traces = []
        for file in self.storage_path.glob("trace_*.json"):
            with open(file, 'r') as f:
                data = json.load(f)
                traces.append(Trace(**data))
        return traces

    def capture_event(self, event: Event):
        """Callback for EventBus to auto-capture tool execution traces."""
        logger.info(f"Capturing trace for event: {event.type}")
        trace = Trace(
            objective=f"Tool execution: {event.data.get('tool_name', 'unknown')}",
            tool_calls=[event.data.get("tool_name", "unknown")],
            results=[str(event.data.get("status", "unknown"))],
            success=bool(event.data.get("success", False)),
            metadata={
                key: event.data.get(key)
                for key in ("call_id", "provider", "status", "error_code", "duration_ms")
                if key in event.data
            },
        )
        self.save_trace(trace)

# Singleton instance and subscription
repository = ExperienceRepository()
event_bus.subscribe(EventType.TOOL_EXECUTION, repository.capture_event)
