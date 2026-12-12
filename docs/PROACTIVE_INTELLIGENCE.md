# Proactive Intelligence and Controlled Autonomy

Phase 13 adds an on-demand objective review and a fail-closed tool gate.
`ProactiveService.review_objectives()` reads active plans and returns
reviewable suggestions for unfinished, overdue, dependency-blocked, or
blocker-marked tasks. Each suggestion includes the task/status and available
date, dependency, or blocker references. It does not claim unsupported risks
or mark work complete.

`request_tool_action()` passes actions to the central orchestrator. Unknown,
blocked, and unclassified tools fail closed. Normal-risk model/proactive calls
require a one-shot confirmation; confirm-risk tools use the same confirmation
flow. Only deterministic fast routes derived from the current user's explicit
command dispatch normal-risk actions directly. Autonomous allowlists and
caller-provided approval booleans are disabled. The model cannot invoke its
own confirmation tool; the user confirms by replying `confirm <id>`.

## Boundaries and limitations

- Objective review runs only when called; there is no scheduler, background
  monitor, notification channel, or external-development feed.
- Suggestions are derived from plan records and are returned for user review.
- Confirmation requests are in-memory and expire after the existing short
  TTL. They bind the tool name, risk, and deep-copied arguments, and are
  consumed once.
- The MCP process-launch and direct call APIs are disabled until their tools
  have trusted risk classifications and central dispatch.
- Python tool handler functions remain callable by code running inside the
  process. The orchestrator is an application boundary, not an OS sandbox.
- Tool results are returned to the caller. This phase does not automatically
  create experience records, learn from outcomes, or retry failed workflows.
- Planning suggestions and tool execution are separate. No workflow is started
  by the monitor.

`tests/test_proactive_intelligence.py` uses a temporary SQLite database and
fake tools to test evidence-grounded objective review and policy gates.
