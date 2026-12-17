"""
Event Bus for VESPER.
Facilitates decoupled, proactive communication between components and agents.
Includes proactive trigger handling.
"""

import logging
from typing import Callable, Dict, List, Any
from dataclasses import dataclass, field
import uuid
from enum import Enum

logger = logging.getLogger(__name__)

class EventType(Enum):
    TASK_CREATED = "TASK_CREATED"
    TASK_STATUS_CHANGED = "TASK_STATUS_CHANGED"
    TASK_COMPLETED = "TASK_COMPLETED"
    TASK_FAILED = "TASK_FAILED"
    TASK_PROGRESS = "TASK_PROGRESS"
    TASK_STEP_STARTED = "TASK_STEP_STARTED"
    TASK_STEP_COMPLETED = "TASK_STEP_COMPLETED"
    TASK_STEP_FAILED = "TASK_STEP_FAILED"
    TASK_AWAITING_AUTHORIZATION = "TASK_AWAITING_AUTHORIZATION"
    TASK_AWAITING_CLARIFICATION = "TASK_AWAITING_CLARIFICATION"
    TASK_PAUSED = "TASK_PAUSED"
    TASK_CANCELLED = "TASK_CANCELLED"
    PROACTIVE_SUGGESTION = "PROACTIVE_SUGGESTION"
    TOOL_EXECUTION = "tool_execution"

@dataclass
class Event:
    type: EventType
    data: Dict[str, Any] = field(default_factory=dict)
    source: str = "unknown"

@dataclass
class Trigger:
    trigger_id: str = field(default_factory=lambda: str(uuid.uuid4()))
    event_type: EventType = None
    condition: Callable[[Event], bool] = lambda e: True
    action: Callable[[Event], None] = lambda e: None

class EventBus:
    def __init__(self):
        self._subscribers: Dict[EventType, List[Callable[[Event], None]]] = {}
        self._triggers: List[Trigger] = []
        logger.info("Event Bus initialized.")


    def subscribe(self, event_type: EventType, callback: Callable[[Event], None]):
        if event_type not in self._subscribers:
            self._subscribers[event_type] = []
        self._subscribers[event_type].append(callback)
        logger.info(f"Subscribed to event type: {event_type}")

    def add_trigger(self, trigger: Trigger):
        self._triggers.append(trigger)
        logger.info(f"Proactive trigger added: {trigger.trigger_id} for {trigger.event_type}")

    def publish(self, event: Event):
        logger.info(f"Publishing event: {event.type} from {event.source}")

        # 1. Handle standard subscribers
        if event.type in self._subscribers:
            for callback in self._subscribers[event.type]:
                try:
                    callback(event)
                except Exception as e:
                    logger.error(f"Error executing callback for {event.type}: {e}")

        # 2. Handle proactive triggers
        for trigger in self._triggers:
            if trigger.event_type == event.type:
                if trigger.condition(event):
                    logger.info(f"Trigger {trigger.trigger_id} activated by event {event.type}")
                    try:
                        trigger.action(event)
                    except Exception as e:
                        logger.error(f"Error executing trigger {trigger.trigger_id}: {e}")

event_bus = EventBus()

