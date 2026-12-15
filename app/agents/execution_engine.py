import logging
from typing import Dict, Any
from app.agents.planner import Planner
from app.agents.verifier import Verifier
from app.tools.orchestrator import ToolOrchestrator
from app.tools.registry import registry
from app.core.learning import Trace
from app.core.repository import repository as learning_repo

logger = logging.getLogger(__name__)


class ExecutionEngine:
    """
    Coordinates the Plan-Execute-Verify loop.

    Bounded retries and explicit stopping conditions: the engine never runs an
    unbounded loop. It re-plans only up to `max_attempts` times, and each
    re-plan receives the verified outcomes of the previous attempt so the
    planner can avoid repeating a known-failed approach.
    """

    def __init__(
        self,
        *,
        max_attempts: int = 3,
        planner=None,
        executor=None,
        verifier=None,
        trace_repository=None,
    ):
        self.planner = planner or Planner()
        self.executor = executor or ToolOrchestrator(registry)
        self.verifier = verifier or Verifier()
        self.trace_repository = trace_repository or learning_repo
        self.max_attempts = max(1, int(max_attempts))

    def run(self, objective: str) -> Dict[str, Any]:
        feedback = None
        final_results = []
        success = False

        for attempt in range(1, self.max_attempts + 1):
            logger.info("Execution attempt %d/%d: %s", attempt, self.max_attempts, objective)

            # 1. Plan (receives prior-attempt feedback on re-plans)
            plan = self.planner.plan(objective, feedback=feedback)
            if not plan:
                return {
                    "ok": False,
                    "status": "no_plan",
                    "attempts": attempt,
                    "results": [],
                    "detail": "Planner produced no steps for this objective",
                }

            # 2. Execute
            results = self.executor.execute_plan(plan)
            final_results = results

            # 3. Verify
            if self.verifier.verify(results, self.executor):
                logger.info("Task completed successfully on attempt %d", attempt)
                success = True
                break

            logger.warning("Verification failed on attempt %d", attempt)
            feedback = self.verifier.describe_failures(results)

        # Log trace for learning
        trace = Trace(
            objective=objective,
            tool_calls=[str(r.tool_name) for r in final_results],
            results=[str(r.output) for r in final_results],
            success=success,
        )
        self.trace_repository.save_trace(trace)

        # Bounded stop: never loop indefinitely.
        if success:
            return {"ok": True, "status": "succeeded", "attempts": attempt, "results": final_results}

        return {
            "ok": False,
            "status": "exhausted",
            "attempts": self.max_attempts,
            "results": final_results,
            "detail": "Reached the bounded re-plan limit without verification success",
        }
