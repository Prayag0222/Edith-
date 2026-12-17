"""User-directed planning with evidence links and historical decisions."""

import json
import hashlib
import math
from datetime import date

from app.memory.database import get_connection


def _text(value, field):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a non-empty string")
    return value.strip()


def _goal_key(goal):
    return " ".join(str(goal).split()).casefold()


def _assert_unique_active_goal(connection, goal_text, *, except_plan_id=None):
    key = _goal_key(goal_text)
    active = connection.execute(
        "SELECT id, title, goal_text FROM plans WHERE status = 'active'"
    ).fetchall()
    if any(
        row["id"] != except_plan_id
        and _goal_key(row["goal_text"] or row["title"]) == key
        for row in active
    ):
        raise ValueError("An active plan already exists for this goal; replan that version")


class PlanningService:
    """Store plans and transparent decision comparisons; never executes tasks."""

    def __init__(self, decomposer=None):
        self.decomposer = decomposer

    def create_execution_checkpoint(self, task_id, goal_text, plan):
        """Persist plan structure and fingerprints, never tool arguments or outputs."""
        task_id = _text(str(task_id), "task_id")
        goal_text = _text(goal_text, "goal_text")
        with get_connection() as connection:
            row = connection.execute(
                "SELECT id FROM plans WHERE orchestration_task_id = ?", (task_id,)
            ).fetchone()
            if row is None:
                cursor = connection.execute("""
                    INSERT INTO plans (title, goal_text, description, status, orchestration_task_id,
                        execution_status, execution_progress)
                    VALUES (?, ?, 'Agent execution checkpoint', 'active', ?, 'running', 0)
                """, (goal_text[:240], goal_text[:2000], task_id))
                plan_id = cursor.lastrowid
            else:
                plan_id = row["id"]
                connection.execute(
                    "UPDATE plans SET goal_text = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
                    (goal_text[:2000], plan_id),
                )
            step_ids = {}
            for step in plan.steps:
                fingerprint_data = {
                    "tool": step.tool_name, "arguments": step.arguments,
                    "dependencies": list(step.depends_on), "condition": step.condition,
                    "verification": (None if step.verification is None else {
                        "tool": step.verification.tool_name,
                        "arguments": step.verification.arguments,
                        "assertions": list(step.verification.assertions),
                    }),
                }
                fingerprint = hashlib.sha256(json.dumps(
                    fingerprint_data, sort_keys=True, ensure_ascii=False,
                    separators=(",", ":"), allow_nan=False,
                ).encode("utf-8")).hexdigest()
                existing = connection.execute("""
                    SELECT id, execution_fingerprint FROM plan_tasks
                    WHERE plan_id = ? AND execution_step_key = ?
                """, (plan_id, step.step_id)).fetchone()
                if existing is None:
                    cursor = connection.execute("""
                        INSERT INTO plan_tasks (plan_id, title, description, execution_step_key,
                            execution_state, execution_fingerprint, execution_tool_name)
                        VALUES (?, ?, ?, ?, 'pending', ?, ?)
                    """, (plan_id, step.description[:300], step.description[:1000],
                          step.step_id, fingerprint, step.tool_name))
                    task_step_id = cursor.lastrowid
                    connection.execute("""
                        INSERT INTO plan_task_events (task_id, new_status, reason)
                        VALUES (?, 'todo', 'Agent step checkpoint created')
                    """, (task_step_id,))
                else:
                    task_step_id = existing["id"]
                    if existing["execution_fingerprint"] != fingerprint:
                        state = connection.execute(
                            "SELECT execution_state FROM plan_tasks WHERE id = ?", (task_step_id,)
                        ).fetchone()["execution_state"]
                        if state in {"succeeded", "running", "awaiting_authorization"}:
                            raise ValueError("Replanned step conflicts with persisted execution state")
                        connection.execute("""
                            UPDATE plan_tasks SET execution_fingerprint = ?, execution_tool_name = ?,
                                title = ?, description = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
                        """, (fingerprint, step.tool_name, step.description[:300],
                              step.description[:1000], task_step_id))
                step_ids[step.step_id] = task_step_id
            for step in plan.steps:
                task_step_id = step_ids[step.step_id]
                connection.execute(
                    "DELETE FROM plan_task_dependencies WHERE task_id = ?", (task_step_id,)
                )
                for dependency in step.depends_on:
                    dependency_id = step_ids[dependency]
                    connection.execute("""
                        INSERT OR IGNORE INTO plan_task_dependencies (task_id, depends_on_task_id)
                        VALUES (?, ?)
                    """, (task_step_id, dependency_id))
            connection.execute("""
                UPDATE plans SET execution_status = 'running', execution_error = NULL,
                    updated_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (plan_id,))
        return self.get_execution_checkpoint(task_id)

    def update_execution_checkpoint(self, task_id, status, progress, *, current_step=None, error=None):
        allowed = {"planned", "running", "awaiting_authorization", "awaiting_clarification",
                   "paused", "partially_completed", "completed", "failed", "cancelled"}
        if status not in allowed or not isinstance(progress, (int, float)) or not 0 <= progress <= 1:
            raise ValueError("Invalid execution checkpoint status or progress")
        with get_connection() as connection:
            cursor = connection.execute("""
                UPDATE plans SET execution_status = ?, execution_progress = ?, current_step_key = ?,
                    execution_error = ?, updated_at = CURRENT_TIMESTAMP
                WHERE orchestration_task_id = ?
            """, (status, float(progress), current_step, str(error)[:500] if error else None, str(task_id)))
            if cursor.rowcount != 1:
                raise ValueError("Unknown execution checkpoint")
        return self.get_execution_checkpoint(task_id)

    def update_execution_step(self, task_id, step_key, status, *, attempt_count=0,
                              call_id=None, tool_name="", evidence_summary=None):
        states = {"pending", "running", "awaiting_authorization", "awaiting_clarification",
                  "paused", "succeeded", "failed", "skipped", "cancelled", "unverified"}
        if status not in states:
            raise ValueError("Unsupported execution step state")
        database_status = {
            "pending": "todo", "running": "doing", "awaiting_authorization": "blocked",
            "awaiting_clarification": "blocked", "paused": "blocked", "succeeded": "done",
            "failed": "blocked", "skipped": "todo", "cancelled": "cancelled", "unverified": "blocked",
        }[status]
        with get_connection() as connection:
            row = connection.execute("""
                SELECT task.id, task.status FROM plan_tasks AS task
                JOIN plans AS plan ON plan.id = task.plan_id
                WHERE plan.orchestration_task_id = ? AND task.execution_step_key = ?
            """, (str(task_id), str(step_key))).fetchone()
            if row is None:
                raise ValueError("Unknown execution step checkpoint")
            evidence_id = None
            if status == "succeeded":
                if not isinstance(evidence_summary, str) or not evidence_summary.strip():
                    raise ValueError("Verified step completion requires an evidence summary")
                cursor = connection.execute("""
                    INSERT INTO execution_evidence (plan_task_id, tool_name, summary)
                    VALUES (?, ?, ?)
                """, (row["id"], str(tool_name)[:128], evidence_summary[:500]))
                evidence_id = cursor.lastrowid
            connection.execute("""
                UPDATE plan_tasks SET status = ?, execution_state = ?, execution_attempts = ?,
                    last_tool_call_id = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (database_status, status, max(0, int(attempt_count)),
                  str(call_id)[:128] if call_id else None, row["id"]))
            connection.execute("""
                INSERT INTO plan_task_events (task_id, previous_status, new_status, reason,
                    execution_evidence_id)
                VALUES (?, ?, ?, ?, ?)
            """, (row["id"], row["status"], database_status,
                  f"Agent execution: {status}", evidence_id))
        return evidence_id

    def get_execution_checkpoint(self, task_id):
        with get_connection() as connection:
            plan = connection.execute(
                "SELECT * FROM plans WHERE orchestration_task_id = ?", (str(task_id),)
            ).fetchone()
            if plan is None:
                return None
            result = dict(plan)
            result["steps"] = []
            for row in connection.execute(
                "SELECT * FROM plan_tasks WHERE plan_id = ? ORDER BY id", (plan["id"],)
            ).fetchall():
                item = dict(row)
                item["dependencies"] = [edge["depends_on_task_id"] for edge in connection.execute(
                    "SELECT depends_on_task_id FROM plan_task_dependencies WHERE task_id = ?", (row["id"],)
                ).fetchall()]
                item["evidence"] = [dict(evidence) for evidence in connection.execute(
                    "SELECT tool_name, summary, created_at FROM execution_evidence WHERE plan_task_id = ? ORDER BY id",
                    (row["id"],),
                ).fetchall()]
                result["steps"].append(item)
            return result

    def propose_from_goal(self, goal_text, **metadata):
        """Ask an injected LLM adapter for suggestions, stored only as a draft."""
        goal_text = _text(goal_text, "goal_text")
        if self.decomposer is None:
            raise RuntimeError("A planning suggestion provider was not configured")
        suggestion = self.decomposer(goal_text)
        if not isinstance(suggestion, dict):
            raise ValueError("Decomposer must return a structured proposal")
        return self.propose_plan(
            goal_text,
            title=suggestion.get("title") or goal_text,
            description=suggestion.get("description"),
            tasks=suggestion.get("tasks"),
            missing_information=suggestion.get("missing_information", []),
            uncertainties=suggestion.get("uncertainties", []),
            known_blockers=suggestion.get("known_blockers", []),
            generator="llm",
            **metadata,
        )

    def propose_plan(
        self, goal_text, *, title, tasks, description=None, generator="user",
        goal_memory_id=None, goal_source_message_id=None, replaces_plan_id=None,
        missing_information=None, uncertainties=None, known_blockers=None,
    ):
        """Persist a draft decomposition without creating or changing a plan."""
        goal_text = _text(goal_text, "goal_text")
        title = _text(title, "title")
        if generator not in {"user", "llm"}:
            raise ValueError("generator must be user or llm")
        if not isinstance(tasks, list) or not tasks:
            raise ValueError("A proposal requires at least one task")
        missing_information = _string_list(missing_information, "missing_information")
        uncertainties = _string_list(uncertainties, "uncertainties")
        blockers = _validate_proposal_blockers(known_blockers or [], len(tasks))
        normalized_tasks = _validate_proposal_tasks(tasks)
        _validate_proposal_dependencies(normalized_tasks)

        with get_connection() as connection:
            if replaces_plan_id is not None:
                existing = connection.execute(
                    "SELECT status FROM plans WHERE id = ?", (replaces_plan_id,)
                ).fetchone()
                if existing is None or existing["status"] != "active":
                    raise ValueError("A replanning proposal must reference an active plan")
            cursor = connection.execute("""
                INSERT INTO plan_proposals (
                    goal_text, title, description, generator, replaces_plan_id,
                    goal_memory_id, goal_source_message_id,
                    missing_information_json, uncertainties_json,
                    known_blockers_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, '[]')
            """, (
                goal_text, title, description, generator, replaces_plan_id,
                goal_memory_id, goal_source_message_id,
                json.dumps(missing_information, ensure_ascii=False),
                json.dumps(uncertainties, ensure_ascii=False),
            ))
            proposal_id = cursor.lastrowid
            task_ids = []
            for ordinal, task in enumerate(normalized_tasks):
                task_cursor = connection.execute("""
                    INSERT INTO plan_proposal_tasks (
                        proposal_id, ordinal, milestone, title, description,
                        priority, due_date
                    ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """, (
                    proposal_id, ordinal, task["milestone"], task["title"],
                    task["description"], task["priority"], task["due_date"],
                ))
                task_ids.append(task_cursor.lastrowid)
            for ordinal, task in enumerate(normalized_tasks):
                for dependency_index in task["depends_on"]:
                    connection.execute("""
                        INSERT INTO plan_proposal_dependencies (task_id, depends_on_task_id)
                        VALUES (?, ?)
                    """, (task_ids[ordinal], task_ids[dependency_index]))

            for blocker in blockers:
                evidence_id = self._add_planning_evidence(
                    connection,
                    target_type="proposal",
                    target_id=proposal_id,
                    evidence=blocker["evidence"],
                    note=blocker["description"],
                )
                blocker["evidence_link_id"] = evidence_id
                del blocker["evidence"]
            connection.execute(
                "UPDATE plan_proposals SET known_blockers_json = ? WHERE id = ?",
                (json.dumps(blockers, ensure_ascii=False), proposal_id),
            )
        return self.get_proposal(proposal_id)

    def get_proposal(self, proposal_id):
        with get_connection() as connection:
            row = connection.execute(
                "SELECT * FROM plan_proposals WHERE id = ?", (proposal_id,)
            ).fetchone()
            if row is None:
                return None
            proposal = dict(row)
            for column, key in (
                ("missing_information_json", "missing_information"),
                ("uncertainties_json", "uncertainties"),
                ("known_blockers_json", "known_blockers"),
            ):
                proposal[key] = json.loads(proposal.pop(column))
            tasks = connection.execute("""
                SELECT * FROM plan_proposal_tasks WHERE proposal_id = ? ORDER BY ordinal
            """, (proposal_id,)).fetchall()
            proposal["tasks"] = []
            for task in tasks:
                item = dict(task)
                item["depends_on"] = [result["ordinal"] for result in connection.execute("""
                    SELECT dependency.ordinal
                    FROM plan_proposal_dependencies AS edge
                    JOIN plan_proposal_tasks AS dependency ON dependency.id = edge.depends_on_task_id
                    WHERE edge.task_id = ? ORDER BY dependency.ordinal
                """, (task["id"],)).fetchall()]
                proposal["tasks"].append(item)
            proposal["evidence"] = [dict(item) for item in connection.execute("""
                SELECT * FROM planning_evidence_links WHERE proposal_id = ? ORDER BY id
            """, (proposal_id,)).fetchall()]
            return proposal

    def reject_proposal(self, proposal_id):
        with get_connection() as connection:
            cursor = connection.execute("""
                UPDATE plan_proposals SET status = 'rejected'
                WHERE id = ? AND status = 'draft'
            """, (proposal_id,))
            if cursor.rowcount != 1:
                raise ValueError("Unknown or already reviewed proposal")
        return self.get_proposal(proposal_id)

    def approve_proposal(self, proposal_id, approval_message_id):
        with get_connection() as connection:
            proposal = connection.execute(
                "SELECT * FROM plan_proposals WHERE id = ? AND status = 'draft'",
                (proposal_id,),
            ).fetchone()
            if proposal is None:
                raise ValueError("Unknown or already reviewed proposal")
            approver = connection.execute(
                "SELECT role FROM messages WHERE id = ?", (approval_message_id,)
            ).fetchone()
            if approver is None or approver["role"] != "user":
                raise ValueError("Approval must reference an existing user message")
            replaced_id = proposal["replaces_plan_id"]
            if replaced_id is not None:
                previous = connection.execute(
                    "SELECT status, superseded_by_plan_id FROM plans WHERE id = ?",
                    (replaced_id,),
                ).fetchone()
                if previous is None or previous["status"] != "active" or previous["superseded_by_plan_id"] is not None:
                    raise ValueError("The plan proposed for replacement is no longer active")
            _assert_unique_active_goal(
                connection, proposal["goal_text"], except_plan_id=replaced_id
            )
            cursor = connection.execute("""
                INSERT INTO plans (
                    title, description, status, goal_memory_id, goal_text,
                    replaces_plan_id, source_proposal_id
                ) VALUES (?, ?, 'active', ?, ?, ?, ?)
            """, (
                proposal["title"], proposal["description"],
                proposal["goal_memory_id"], proposal["goal_text"], replaced_id, proposal_id,
            ))
            plan_id = cursor.lastrowid
            proposal_tasks = connection.execute("""
                SELECT * FROM plan_proposal_tasks WHERE proposal_id = ? ORDER BY ordinal
            """, (proposal_id,)).fetchall()
            task_id_map = {}
            for source_task in proposal_tasks:
                task_cursor = connection.execute("""
                    INSERT INTO plan_tasks (
                        plan_id, title, description, status, priority, due_date, milestone
                    ) VALUES (?, ?, ?, 'todo', ?, ?, ?)
                """, (
                    plan_id, source_task["title"], source_task["description"],
                    source_task["priority"], source_task["due_date"],
                    source_task["milestone"],
                ))
                task_id_map[source_task["id"]] = task_cursor.lastrowid
                connection.execute("""
                    INSERT INTO plan_task_events (task_id, new_status, reason)
                    VALUES (?, 'todo', 'Plan approved')
                """, (task_cursor.lastrowid,))
            for source_task in proposal_tasks:
                edges = connection.execute("""
                    SELECT depends_on_task_id FROM plan_proposal_dependencies WHERE task_id = ?
                """, (source_task["id"],)).fetchall()
                for edge in edges:
                    connection.execute("""
                        INSERT INTO plan_task_dependencies (task_id, depends_on_task_id)
                        VALUES (?, ?)
                    """, (task_id_map[source_task["id"]], task_id_map[edge["depends_on_task_id"]]))

            evidence_map = {}
            proposal_evidence = connection.execute("""
                SELECT * FROM planning_evidence_links WHERE proposal_id = ? ORDER BY id
            """, (proposal_id,)).fetchall()
            for evidence in proposal_evidence:
                copied = self._add_planning_evidence(
                    connection,
                    target_type="plan",
                    target_id=plan_id,
                    evidence=_evidence_source(evidence),
                    note=evidence["note"],
                )
                evidence_map[evidence["id"]] = copied
            for blocker in json.loads(proposal["known_blockers_json"]):
                task_ordinal = blocker["task_ordinal"]
                connection.execute("""
                    INSERT INTO plan_blockers (
                        task_id, description, certainty, evidence_link_id
                    ) VALUES (?, ?, 'evidence', ?)
                """, (
                    task_id_map[proposal_tasks[task_ordinal]["id"]],
                    blocker["description"],
                    evidence_map[blocker["evidence_link_id"]],
                ))
                connection.execute("""
                    UPDATE plan_tasks SET status = 'blocked', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ?
                """, (task_id_map[proposal_tasks[task_ordinal]["id"]],))
                connection.execute("""
                    INSERT INTO plan_task_events (task_id, previous_status, new_status, reason)
                    VALUES (?, 'todo', 'blocked', ?)
                """, (task_id_map[proposal_tasks[task_ordinal]["id"]], blocker["description"]))
            if replaced_id is not None:
                connection.execute("""
                    UPDATE plans SET status = 'on_hold', superseded_by_plan_id = ?,
                        updated_at = CURRENT_TIMESTAMP WHERE id = ?
                """, (plan_id, replaced_id))
            connection.execute("""
                UPDATE plan_proposals SET status = 'approved', approved_at = CURRENT_TIMESTAMP,
                    approval_message_id = ? WHERE id = ?
            """, (approval_message_id, proposal_id))
        return self.get_plan(plan_id)

    def create_plan(
        self, title, *, description=None, target_date=None, goal_memory_id=None,
        goal_text=None,
    ):
        title = _text(title, "title")
        if target_date is not None:
            date.fromisoformat(target_date)
        with get_connection() as connection:
            effective_goal = goal_text or title
            _assert_unique_active_goal(connection, effective_goal)
            cursor = connection.execute("""
                INSERT INTO plans (
                    title, description, target_date, goal_memory_id, goal_text
                ) VALUES (?, ?, ?, ?, ?)
            """, (title, description, target_date, goal_memory_id, effective_goal))
            return cursor.lastrowid

    def set_plan_status(self, plan_id, status):
        if status not in {"active", "on_hold", "completed", "cancelled"}:
            raise ValueError("Unsupported plan status")
        with get_connection() as connection:
            plan = connection.execute(
                "SELECT id, title, goal_text FROM plans WHERE id = ?", (plan_id,)
            ).fetchone()
            if plan is None:
                raise ValueError("Unknown plan")
            if status == "completed":
                unfinished = connection.execute("""
                    SELECT COUNT(*) FROM plan_tasks
                    WHERE plan_id = ? AND status NOT IN ('done', 'cancelled')
                """, (plan_id,)).fetchone()[0]
                if unfinished:
                    raise ValueError("Plan has unfinished tasks")
            if status == "active":
                _assert_unique_active_goal(
                    connection, plan["goal_text"] or plan["title"], except_plan_id=plan_id
                )
            connection.execute("""
                UPDATE plans SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (status, plan_id))
        return self.get_plan(plan_id)

    def add_task(
        self, plan_id, title, *, description=None, priority=0, due_date=None,
        depends_on=(), milestone=None,
    ):
        title = _text(title, "title")
        if due_date is not None:
            date.fromisoformat(due_date)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise ValueError("priority must be an integer")
        dependencies = list(dict.fromkeys(depends_on or ()))
        with get_connection() as connection:
            if connection.execute(
                "SELECT 1 FROM plans WHERE id = ?", (plan_id,)
            ).fetchone() is None:
                raise ValueError("Unknown plan")
            if dependencies:
                placeholders = ",".join("?" for _ in dependencies)
                rows = connection.execute(
                    f"SELECT id, plan_id, status FROM plan_tasks WHERE id IN ({placeholders})",
                    dependencies,
                ).fetchall()
                if (
                    len(rows) != len(dependencies)
                    or any(row["plan_id"] != plan_id for row in rows)
                ):
                    raise ValueError("Dependencies must be tasks in the same plan")
            cursor = connection.execute("""
                INSERT INTO plan_tasks (
                    plan_id, title, description, priority, due_date, milestone
                ) VALUES (?, ?, ?, ?, ?, ?)
            """, (plan_id, title, description, priority, due_date, milestone))
            task_id = cursor.lastrowid
            connection.execute("""
                INSERT INTO plan_task_events (task_id, new_status, reason)
                VALUES (?, 'todo', 'Task added')
            """, (task_id,))
            for dependency_id in dependencies:
                connection.execute("""
                    INSERT INTO plan_task_dependencies (task_id, depends_on_task_id)
                    VALUES (?, ?)
                """, (task_id, dependency_id))
            return task_id

    def update_task_status(
        self, task_id, status, *, reason=None, evidence_link_id=None
    ):
        if status not in {"todo", "doing", "blocked", "done", "cancelled"}:
            raise ValueError("Unsupported task status")
        with get_connection() as connection:
            task = connection.execute(
                "SELECT * FROM plan_tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if task is None:
                raise ValueError("Unknown task")
            if task["status"] == status:
                return dict(task)
            if status == "done":
                if evidence_link_id is None:
                    raise ValueError("Completion requires an explicit evidence link")
                evidence_link = connection.execute("""
                    SELECT task_id FROM planning_evidence_links WHERE id = ?
                """, (evidence_link_id,)).fetchone()
                if evidence_link is None or evidence_link["task_id"] != task_id:
                    raise ValueError("Completion evidence must be linked to this task")
                unfinished = connection.execute("""
                    WITH RECURSIVE ancestors(id) AS (
                        SELECT depends_on_task_id FROM plan_task_dependencies WHERE task_id = ?
                        UNION
                        SELECT edge.depends_on_task_id
                        FROM plan_task_dependencies AS edge
                        JOIN ancestors ON edge.task_id = ancestors.id
                    )
                    SELECT COUNT(*) FROM ancestors
                    JOIN plan_tasks AS dependency ON dependency.id = ancestors.id
                    WHERE dependency.status != 'done'
                """, (task_id,)).fetchone()[0]
                open_blockers = connection.execute("""
                    SELECT COUNT(*) FROM plan_blockers
                    WHERE task_id = ? AND status = 'open'
                """, (task_id,)).fetchone()[0]
                if unfinished or open_blockers:
                    raise ValueError("Task has unfinished dependencies or open blockers")
            connection.execute("""
                UPDATE plan_tasks SET status = ?, updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (status, task_id))
            connection.execute("""
                INSERT INTO plan_task_events (
                    task_id, previous_status, new_status, reason, evidence_link_id
                ) VALUES (?, ?, ?, ?, ?)
            """, (task_id, task["status"], status, reason, evidence_link_id))
            return dict(connection.execute(
                "SELECT * FROM plan_tasks WHERE id = ?", (task_id,)
            ).fetchone())

    def add_blocker(
        self, task_id, description, *, certainty="uncertain", evidence_link_id=None
    ):
        description = _text(description, "description")
        if certainty not in {"evidence", "uncertain"}:
            raise ValueError("certainty must be evidence or uncertain")
        if certainty == "evidence" and evidence_link_id is None:
            raise ValueError("Evidence-backed blocker requires an evidence link")
        with get_connection() as connection:
            task = connection.execute(
                "SELECT status FROM plan_tasks WHERE id = ?", (task_id,)
            ).fetchone()
            if task is None:
                raise ValueError("Unknown task")
            if task["status"] in {"done", "cancelled"}:
                raise ValueError("Cannot block a completed or cancelled task")
            if evidence_link_id is not None:
                linked = connection.execute(
                    "SELECT task_id FROM planning_evidence_links WHERE id = ?",
                    (evidence_link_id,),
                ).fetchone()
                if linked is None or linked["task_id"] != task_id:
                    raise ValueError("Blocker evidence must be linked to this task")
            cursor = connection.execute("""
                INSERT INTO plan_blockers (
                    task_id, description, certainty, evidence_link_id
                ) VALUES (?, ?, ?, ?)
            """, (task_id, description, certainty, evidence_link_id))
            previous = task["status"]
            connection.execute("""
                UPDATE plan_tasks SET status = 'blocked', updated_at = CURRENT_TIMESTAMP
                WHERE id = ?
            """, (task_id,))
            connection.execute("""
                INSERT INTO plan_task_events (task_id, previous_status, new_status, reason)
                VALUES (?, ?, 'blocked', ?)
            """, (task_id, previous, description))
            return cursor.lastrowid

    def resolve_blocker(self, blocker_id):
        with get_connection() as connection:
            blocker = connection.execute(
                "SELECT task_id, status FROM plan_blockers WHERE id = ?",
                (blocker_id,),
            ).fetchone()
            if blocker is None:
                raise ValueError("Unknown blocker")
            if blocker["status"] == "resolved":
                return False
            connection.execute("""
                UPDATE plan_blockers SET status = 'resolved',
                    resolved_at = CURRENT_TIMESTAMP WHERE id = ?
            """, (blocker_id,))
            remaining = connection.execute("""
                SELECT COUNT(*) FROM plan_blockers
                WHERE task_id = ? AND status = 'open'
            """, (blocker["task_id"],)).fetchone()[0]
            if not remaining:
                task = connection.execute(
                    "SELECT status FROM plan_tasks WHERE id = ?",
                    (blocker["task_id"],),
                ).fetchone()
                connection.execute("""
                    UPDATE plan_tasks SET status = 'todo', updated_at = CURRENT_TIMESTAMP
                    WHERE id = ? AND status = 'blocked'
                """, (blocker["task_id"],))
                if task["status"] == "blocked":
                    connection.execute("""
                        INSERT INTO plan_task_events (
                            task_id, previous_status, new_status, reason
                        ) VALUES (?, 'blocked', 'todo', 'Blocker resolved')
                    """, (blocker["task_id"],))
            return True

    def compare_options(
        self, plan_id, question, criteria, options, *, supersedes_decision_id=None
    ):
        question = _text(question, "question")
        normalized_criteria = _validate_criteria(criteria)
        if not isinstance(options, list) or len(options) < 2:
            raise ValueError("At least two options are required")
        with get_connection() as connection:
            if connection.execute(
                "SELECT 1 FROM plans WHERE id = ?", (plan_id,)
            ).fetchone() is None:
                raise ValueError("Unknown plan")
            if supersedes_decision_id is not None:
                previous = connection.execute("""
                    SELECT plan_id FROM planning_decisions WHERE id = ?
                """, (supersedes_decision_id,)).fetchone()
                if previous is None or previous["plan_id"] != plan_id:
                    raise ValueError("Superseded decision must belong to the same plan")
            cursor = connection.execute("""
                INSERT INTO planning_decisions (
                    plan_id, question, criteria_json, supersedes_decision_id
                ) VALUES (?, ?, ?, ?)
            """, (
                plan_id, question,
                json.dumps(normalized_criteria, sort_keys=True),
                supersedes_decision_id,
            ))
            decision_id = cursor.lastrowid
            for option in options:
                if not isinstance(option, dict):
                    raise ValueError("Each option must be an object")
                title = _text(option.get("title"), "option title")
                scores = option.get("scores")
                if not isinstance(scores, dict) or set(scores) != set(normalized_criteria):
                    raise ValueError("Each option must score every criterion exactly once")
                clean_scores = {}
                for criterion, score in scores.items():
                    if (
                        isinstance(score, bool)
                        or not isinstance(score, (int, float))
                        or not math.isfinite(score)
                        or not 1 <= score <= 5
                    ):
                        raise ValueError("Criterion scores must be between 1 and 5")
                    clean_scores[criterion] = float(score)
                risks = option.get("risks", [])
                if not isinstance(risks, list) or any(not isinstance(item, str) for item in risks):
                    raise ValueError("risks must be a list of strings")
                connection.execute("""
                    INSERT INTO planning_decision_options (
                        decision_id, title, description, scores_json, risks_json
                    ) VALUES (?, ?, ?, ?, ?)
                """, (
                    decision_id, title, option.get("description"),
                    json.dumps(clean_scores, sort_keys=True),
                    json.dumps(risks, ensure_ascii=False),
                ))
        return self.get_decision(decision_id)

    def record_choice(self, decision_id, option_id, *, rationale=None):
        with get_connection() as connection:
            option = connection.execute("""
                SELECT decision_id FROM planning_decision_options WHERE id = ?
            """, (option_id,)).fetchone()
            if option is None or option["decision_id"] != decision_id:
                raise ValueError("Option must belong to decision")
            cursor = connection.execute("""
                INSERT INTO planning_decision_choices (
                    decision_id, selected_option_id, rationale
                ) VALUES (?, ?, ?)
            """, (decision_id, option_id, rationale))
            return cursor.lastrowid

    def link_evidence(
        self, *, memory_id=None, trace_id=None, plan_id=None,
        decision_id=None, note=None,
    ):
        if (plan_id is None) == (decision_id is None):
            raise ValueError("Provide exactly one plan_id or decision_id")
        if (memory_id is None) == (trace_id is None):
            raise ValueError("Provide exactly one memory_id or trace_id")
        with get_connection() as connection:
            if decision_id is not None:
                decision = connection.execute(
                    "SELECT plan_id FROM planning_decisions WHERE id = ?",
                    (decision_id,),
                ).fetchone()
                if decision is None:
                    raise ValueError("Unknown decision")
                if plan_id is not None and plan_id != decision["plan_id"]:
                    raise ValueError("Decision does not belong to plan")
                plan_id = None
            cursor = connection.execute("""
                INSERT INTO planning_evidence (
                    plan_id, decision_id, memory_id, trace_id, note
                ) VALUES (?, ?, ?, ?, ?)
            """, (plan_id, decision_id, memory_id, trace_id, note))
            return cursor.lastrowid

    def link_planning_evidence(
        self, *, plan_id=None, decision_id=None, proposal_id=None, task_id=None,
        memory_id=None, trace_id=None, knowledge_claim_id=None, inference_id=None,
        learning_candidate_id=None, note=None,
    ):
        targets = {
            "plan_id": plan_id, "decision_id": decision_id,
            "proposal_id": proposal_id, "task_id": task_id,
        }
        sources = {
            "memory_id": memory_id, "trace_id": trace_id,
            "knowledge_claim_id": knowledge_claim_id, "inference_id": inference_id,
            "learning_candidate_id": learning_candidate_id,
        }
        target = [(key, value) for key, value in targets.items() if value is not None]
        source = [(key, value) for key, value in sources.items() if value is not None]
        if len(target) != 1 or len(source) != 1:
            raise ValueError("Provide exactly one planning target and one evidence source")
        target_key, target_id = target[0]
        source_key, source_id = source[0]
        with get_connection() as connection:
            table = {
                "plan_id": "plans", "decision_id": "planning_decisions",
                "proposal_id": "plan_proposals", "task_id": "plan_tasks",
            }[target_key]
            if connection.execute(f"SELECT 1 FROM {table} WHERE id = ?", (target_id,)).fetchone() is None:
                raise ValueError("Unknown planning target")
            if target_key == "decision_id" and connection.execute(
                "SELECT 1 FROM planning_decisions WHERE id = ?", (target_id,)
            ).fetchone() is None:
                raise ValueError("Unknown decision")
            source_table = {
                "memory_id": "structured_memories", "trace_id": "experience_traces",
                "knowledge_claim_id": "knowledge_claims", "inference_id": "user_model_inferences",
                "learning_candidate_id": "learning_candidates",
            }[source_key]
            if connection.execute(f"SELECT 1 FROM {source_table} WHERE id = ?", (source_id,)).fetchone() is None:
                raise ValueError("Unknown evidence source")
            values = {**{key: None for key in targets}, **{key: None for key in sources}}
            values[target_key] = target_id
            values[source_key] = source_id
            columns = ", ".join(values) + ", note"
            placeholders = ", ".join("?" for _ in values) + ", ?"
            cursor = connection.execute(
                f"INSERT INTO planning_evidence_links ({columns}) VALUES ({placeholders})",
                (*values.values(), note),
            )
            return cursor.lastrowid

    def _add_planning_evidence(self, connection, *, target_type, target_id, evidence, note=None):
        if not isinstance(evidence, dict):
            raise ValueError("Evidence must identify a supported source")
        allowed = {"memory_id", "trace_id", "knowledge_claim_id", "inference_id", "learning_candidate_id"}
        supplied = {key: value for key, value in evidence.items() if key in allowed and value is not None}
        if len(supplied) != 1:
            raise ValueError("Evidence must identify exactly one supported source")
        source_key, source_id = next(iter(supplied.items()))
        source_table = {
            "memory_id": "structured_memories", "trace_id": "experience_traces",
            "knowledge_claim_id": "knowledge_claims", "inference_id": "user_model_inferences",
            "learning_candidate_id": "learning_candidates",
        }[source_key]
        if connection.execute(f"SELECT 1 FROM {source_table} WHERE id = ?", (source_id,)).fetchone() is None:
            raise ValueError("Unknown evidence source")
        target_column = {"proposal": "proposal_id", "plan": "plan_id"}[target_type]
        cursor = connection.execute(
            f"INSERT INTO planning_evidence_links ({target_column}, {source_key}, note) VALUES (?, ?, ?)",
            (target_id, source_id, note),
        )
        return cursor.lastrowid

    def get_decision(self, decision_id):
        with get_connection() as connection:
            row = connection.execute(
                "SELECT * FROM planning_decisions WHERE id = ?", (decision_id,)
            ).fetchone()
            if row is None:
                return None
            decision = dict(row)
            criteria = json.loads(decision["criteria_json"])
            options = connection.execute("""
                SELECT * FROM planning_decision_options WHERE decision_id = ?
                ORDER BY id
            """, (decision_id,)).fetchall()
            ranked = []
            for row in options:
                item = dict(row)
                item["scores"] = json.loads(item.pop("scores_json"))
                item["risks"] = json.loads(item.pop("risks_json"))
                weighted = []
                total_weight = 0.0
                for name, spec in criteria.items():
                    weight = spec["weight"]
                    score = item["scores"][name]
                    weighted.append(
                        weight * (score if spec["direction"] == "higher" else 6 - score)
                    )
                    total_weight += weight
                item["score"] = sum(weighted) / total_weight
                ranked.append(item)
            ranked.sort(key=lambda item: (item["score"], -item["id"]), reverse=True)
            recommendation = None
            if ranked and (
                len(ranked) == 1 or ranked[0]["score"] > ranked[1]["score"]
            ):
                recommendation = ranked[0]["id"]
            decision["criteria"] = criteria
            decision["options"] = ranked
            decision["recommended_option_id"] = recommendation
            decision["choices"] = [dict(item) for item in connection.execute("""
                SELECT c.*, o.title AS option_title FROM planning_decision_choices AS c
                JOIN planning_decision_options AS o ON o.id = c.selected_option_id
                WHERE c.decision_id = ? ORDER BY c.id
            """, (decision_id,)).fetchall()]
            return decision

    def get_plan(self, plan_id, *, as_of=None):
        as_of = as_of or date.today()
        if isinstance(as_of, str):
            as_of = date.fromisoformat(as_of)
        with get_connection() as connection:
            row = connection.execute("SELECT * FROM plans WHERE id = ?", (plan_id,)).fetchone()
            if row is None:
                return None
            plan = dict(row)
            if plan.get("source_proposal_id") is not None:
                source_proposal = connection.execute(
                    "SELECT missing_information_json, uncertainties_json, known_blockers_json "
                    "FROM plan_proposals WHERE id = ?", (plan["source_proposal_id"],)
                ).fetchone()
                if source_proposal is not None:
                    plan["missing_information"] = json.loads(source_proposal["missing_information_json"])
                    plan["uncertainties"] = json.loads(source_proposal["uncertainties_json"])
            tasks = connection.execute(
                "SELECT * FROM plan_tasks WHERE plan_id = ? ORDER BY priority DESC, id",
                (plan_id,),
            ).fetchall()
            plan["tasks"] = []
            for task in tasks:
                item = dict(task)
                item["dependencies"] = [row["depends_on_task_id"] for row in connection.execute(
                    "SELECT depends_on_task_id FROM plan_task_dependencies WHERE task_id = ?",
                    (task["id"],),
                ).fetchall()]
                item["unmet_dependencies"] = [dict(row) for row in connection.execute(
                    "SELECT dependency.id, dependency.title, dependency.status "
                    "FROM plan_task_dependencies AS edge "
                    "JOIN plan_tasks AS dependency ON dependency.id = edge.depends_on_task_id "
                    "WHERE edge.task_id = ? AND dependency.status != 'done'",
                    (task["id"],),
                ).fetchall()]
                item["blockers"] = [dict(row) for row in connection.execute(
                    "SELECT * FROM plan_blockers WHERE task_id = ? ORDER BY id",
                    (task["id"],),
                ).fetchall()]
                item["history"] = [dict(row) for row in connection.execute(
                    "SELECT * FROM plan_task_events WHERE task_id = ? ORDER BY id", (task["id"],)
                )]
                due_date = item.get("due_date")
                item["due_date_valid"] = None
                item["overdue"] = False
                if due_date is not None:
                    try:
                        parsed_due_date = date.fromisoformat(due_date)
                    except (TypeError, ValueError):
                        item["due_date_valid"] = False
                    else:
                        item["due_date_valid"] = True
                        item["overdue"] = (
                            item["status"] not in {"done", "cancelled"}
                            and parsed_due_date < as_of
                        )
                plan["tasks"].append(item)
            decision_ids = [item["id"] for item in connection.execute(
                "SELECT id FROM planning_decisions WHERE plan_id = ? ORDER BY id",
                (plan_id,),
            ).fetchall()]
            plan["decisions"] = [self.get_decision(item) for item in decision_ids]
            plan["evidence"] = [dict(item) for item in connection.execute(
                "SELECT * FROM planning_evidence WHERE plan_id = ? ORDER BY id",
                (plan_id,),
            ).fetchall()]
            plan["evidence_links"] = [dict(item) for item in connection.execute(
                "SELECT * FROM planning_evidence_links WHERE plan_id = ? ORDER BY id", (plan_id,)
            ).fetchall()]
            return plan


def _validate_criteria(criteria):
    if not isinstance(criteria, dict) or not criteria:
        raise ValueError("criteria must be a non-empty mapping")
    normalized = {}
    for name, spec in criteria.items():
        name = _text(name, "criterion")
        if not isinstance(spec, dict) or set(spec) != {"weight", "direction"}:
            raise ValueError("Each criterion requires weight and direction")
        weight = spec["weight"]
        direction = spec["direction"]
        if (
            isinstance(weight, bool) or not isinstance(weight, (int, float))
            or not math.isfinite(weight) or weight <= 0
        ):
            raise ValueError("Criterion weight must be positive and finite")
        if direction not in {"higher", "lower"}:
            raise ValueError("Criterion direction must be higher or lower")
        normalized[name] = {"weight": float(weight), "direction": direction}
    return normalized


def _string_list(values, field):
    if values is None:
        return []
    if not isinstance(values, list):
        raise ValueError(f"{field} must be a list")
    return [_text(value, field) for value in values]


def _validate_proposal_tasks(tasks):
    normalized = []
    for index, task in enumerate(tasks):
        if not isinstance(task, dict):
            raise ValueError("Each proposed task must be an object")
        title = _text(task.get("title"), "task title")
        milestone = _text(task.get("milestone") or f"Milestone {index + 1}", "milestone")
        priority = task.get("priority", 0)
        if isinstance(priority, bool) or not isinstance(priority, int):
            raise ValueError("task priority must be an integer")
        due_date = task.get("due_date")
        if due_date is not None:
            date.fromisoformat(due_date)
        normalized.append({
            "title": title, "milestone": milestone, "description": task.get("description"),
            "priority": priority, "due_date": due_date, "depends_on": task.get("depends_on", []),
        })
    return normalized


def _validate_proposal_dependencies(tasks):
    for index, task in enumerate(tasks):
        dependencies = task["depends_on"]
        if not isinstance(dependencies, list):
            raise ValueError("depends_on must be a list of task ordinals")
        if any(isinstance(item, bool) or not isinstance(item, int) or item < 0 or item >= len(tasks) or item == index for item in dependencies):
            raise ValueError("Task dependencies must reference another proposed task")
        task["depends_on"] = list(dict.fromkeys(dependencies))
    visiting = set()
    visited = set()

    def visit(index):
        if index in visiting:
            raise ValueError("Task dependencies cannot contain a cycle")
        if index in visited:
            return
        visiting.add(index)
        for dependency in tasks[index]["depends_on"]:
            visit(dependency)
        visiting.remove(index)
        visited.add(index)

    for task_index in range(len(tasks)):
        visit(task_index)


def _validate_proposal_blockers(blockers, task_count):
    if not isinstance(blockers, list):
        raise ValueError("known_blockers must be a list")
    result = []
    for blocker in blockers:
        if not isinstance(blocker, dict):
            raise ValueError("Each known blocker must be an object")
        description = _text(blocker.get("description"), "blocker description")
        ordinal = blocker.get("task_ordinal")
        if isinstance(ordinal, bool) or not isinstance(ordinal, int) or not 0 <= ordinal < task_count:
            raise ValueError("Known blocker must reference a proposed task")
        evidence = blocker.get("evidence")
        if not isinstance(evidence, dict):
            raise ValueError("Known blockers require explicit evidence")
        result.append({"description": description, "task_ordinal": ordinal, "evidence": evidence})
    return result


def _evidence_source(row):
    return {
        key: row[key] for key in (
            "memory_id", "trace_id", "knowledge_claim_id", "inference_id", "learning_candidate_id"
        ) if row[key] is not None
    }
