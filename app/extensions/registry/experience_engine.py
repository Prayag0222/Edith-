import logging
from typing import Dict, Any, List

logger = logging.getLogger(__name__)

class ExperienceEngine:
    """Connects operational experience with the Extension Runtime."""

    def __init__(self, store, learning_engine):
        self.store = store
        self.learning_engine = learning_engine

    def record_experience(self, trace_data: Dict[str, Any]):
        """Records an operational experience trace."""
        try:
            # ExperienceStore.record expect keyword arguments
            self.store.record(**trace_data)
            logger.info("Experience recorded successfully.")
        except Exception as e:
            logger.error(f"Failed to record experience: {e}")

    def retrieve_relevant_experiences(self, task_objective: str, limit: int = 5) -> List[Dict[str, Any]]:
        """Retrieves similar past experiences for a given task."""
        # Using list_for_session as a placeholder for retrieval
        # ExperienceStore does not have a query by task_objective
        return self.store.list_for_session(session_id="*", limit=limit)

    def generate_improvement_proposal(self, strategy_key: str):
        """Generates improvement proposals based on learned strategies."""
        # This would interface with LearningEngine.review or similar
        return self.learning_engine._get(None, strategy_key)
