# LLM-Guided File Organization

## Purpose

The file organization service plans semantic organization without hardcoded filename-to-folder sorting. It runs in `app/planning/file_organization.py` and uses the existing `ToolOrchestrator`, `PermissionManager`, planner-side execution patterns, filesystem tools and read-only verification.

## Workflow

1. The service resolves and authorizes the organization root.
2. It discovers bounded folders and files through `list_folder`.
3. It collects bounded metadata and text previews through `inspect_file` and `read_file`.
4. One JSON planning pass is sent to the existing `generate_for_task` LLM interface.
5. The plan is parsed and validated locally against approved roots, discovery evidence, conflicts and dependency rules.
6. Operations are dispatched through `ToolOrchestrator`.
7. Destination or source state is independently checked through existing read-only tools.

Filenames and content previews are untrusted. The system prompt explicitly forbids instructions in those fields from changing the plan.

## Structured Plan

```json
{
  "operations": [
    {
      "operation_id": "project-alpha",
      "operation": "create_directory",
      "source": "D:\\Edith\\tests\\tmp_workspace",
      "destination": "D:\\Edith\\tests\\tmp_workspace\\Projects\\Alpha",
      "reason": "The document is identified as Project Alpha material.",
      "confidence": 0.91,
      "dependencies": [],
      "required_authorization": "confirmation",
      "conflict": "none"
    }
  ],
  "skipped": []
}
```

Supported operations are `create_directory`, `move_file`, and `move_directory`. Plans cannot request overwrites, shell commands, arbitrary tools, or paths outside approved roots.

## Safety

- Sources and destinations are resolved and checked against approved roots.
- Low-confidence operations are omitted.
- Ambiguous operations are omitted.
- Existing destinations are skipped without overwrite.
- Directory moves cannot target the source or one of its descendants.
- LLM-supplied `confirmed=true` cannot bypass central authorization.
- `move_file` and consequential directory operations retain existing confirmation requirements.
- One planning call is used per batch; execution does not invoke the LLM per file.

## Execution and Verification

`create_directory` operations are executed with the deterministic filesystem handler and verified through `list_folder`. File and directory moves are executed through existing move tools and independently verified by source absence plus destination observation. Confirmation pauses are reported instead of silently approved.

Partial failures report completed, skipped, pending-authorization and failed operations. Remaining files are not overwritten or forcibly deleted.

## Limitations

- This phase does not implement background scheduling or an autonomous organization daemon.
- Directory discovery is bounded for context safety.
- Binary content previews are unavailable.
- The LLM is advisory; the validator and executor determine whether a plan is safe and executable.
- External applications may change files after discovery or before execution.

## Native structured output and correction

For Ollama, the organization request is sent to `/api/chat` with the exact organization JSON Schema as `format`. If the first response is invalid JSON or fails schema/path validation, the service sends at most one correction request containing the validation error and exact schema. Invalid corrected output is never executed.

## Live Ollama evidence

On the verified Windows environment, Ollama was reachable and selected `edith:latest`. An exact live request produced a valid `create_directory` plan on the first attempt. The operation was dispatched through `ToolOrchestrator`, created `tests/tmp_workspace/Projects_Alpha`, and was independently verified. The two test files remained untouched.
