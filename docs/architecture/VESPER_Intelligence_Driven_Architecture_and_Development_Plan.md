# VESPER — Intelligence-Driven Architecture & Development Plan

> **Core architectural principle:** VESPER is an LLM-driven personal AI system. Python infrastructure provides capabilities, execution, observation, memory integration, runtime coordination and safety. It must not replace the model as the decision-maker.

**Document purpose:** Preserve the agreed architecture discussion, target operating model and minimum implementation direction as a repository reference.

---

## 1. Technology Selection Principle

For every new VESPER capability, evaluate the latest suitable technologies available.

Prioritize:
- **Free and open-source.**
- **Local-first and offline-capable.**
- **Fast and resource-efficient.**
- **Accurate and reliable.**
- **Easy to integrate and maintain.**
- **Actively maintained with good documentation.**
- **Compatible with VESPER's hardware and existing architecture.**

Research current technologies before selecting libraries or frameworks. Compare alternatives when meaningful.

Prefer mature, proven libraries over reinventing existing functionality.

Do not select a technology merely because it is newer. Benchmark and evaluate its suitability.

---

## 2. Core Intelligence Architecture

VESPER separates decision-making from deterministic execution:

### LLM — Intelligence

- Natural-language understanding.
- Reasoning and decision-making.
- Tool selection and structured argument generation.
- Multi-turn tool calling.
- Evaluation of observations and execution results.
- Deciding when to continue, recover, delegate or finish.

### Memory — Context and Experience

- Conversation context.
- Working memory.
- Persistent preferences and instructions.
- Episodic and semantic memory.
- Retrieval of relevant historical information.
- Learning from user corrections and recurring behavior.

### Python Runtime — Execution Infrastructure

- Tool schemas and validation.
- Authorization and permissions.
- Tool dispatch and execution.
- Execution state, timeouts and cancellation.
- Structured results and observations.
- Independent verification of important actions.

**Guiding principle:** The LLM decides what should happen. Python safely executes and verifies the decision.

---

## 3. Interaction and Routing Strategy

VESPER supports three distinct interaction patterns:

### A. Ordinary conversation

- Natural conversation.
- No unnecessary tool calls.
- No Planner or ExecutionEngine for ordinary responses.

### B. Conversational instructions and memory

- Recognize requests such as "remember this", "always do this" and temporary instructions.
- Capture relevant information through the existing memory system.
- Distinguish temporary, session-level and persistent preferences.
- Retrieve relevant instructions in future conversations.
- Do not unnecessarily create execution plans for conversational memory requests.

### C. Action and automation

- Use direct LLM tool calling for simple requests.
- Use iterative multi-turn tool calling when results determine subsequent actions.
- Use the existing Planner and ExecutionEngine for genuinely complex tasks.
- Preserve authorization and verification throughout execution.

Do not introduce hardcoded intent-to-action workflows.

---

### Implementation Note — Conversational Memory Instruction Routing (T-06)

Conversational memory instructions such as *"Remember that in the next turn, if I ask for system status, show RAM and CPU"* are now recognized before any action or Planner routing.

**Flow:**
1. `RequestUnderstandingService.understand()` sets `is_memory_instruction` and `memory_content` on `RequestUnderstanding`. A lightweight regex pre-filter (`_MEMORY_INSTRUCTION`) catches short instructions that would otherwise short-circuit before LLM parsing; the LLM makes the final classification.
2. `VesperAssistant.respond_stream()` checks `understanding.is_memory_instruction` immediately after the ambiguity check and before the `action_request` Planner gate.
3. `_process_memory_instruction()` stores the instruction through the existing `StructuredMemoryService.remember()` and confirms persistence with an independent `find()` before acknowledging success.

**Lifetime handling** reuses the existing `valid_from`/`valid_to` fields and the existing `search_structured_memories()` lifecycle filter:
- **Persistent:** no `valid_to` — retrievable indefinitely.
- **Session-level:** `session_id` scoped to `ConversationService.session_id` — only visible within the same session, not leaked to unrelated sessions.
- **One-shot:** `valid_to` set to the current UTC date; additionally marked `consumed_at` after successful use so it cannot be repeated.

**Structured memory schema** (`structured_memories` table): two additive columns — `session_id TEXT` and `consumed_at TEXT`. Migration added via `SCHEMA_VERSION` bump (15 → 16). Additive only; existing databases keep working.

**One-shot consumption:** after a successful response, `_consume_instruction()` marks matching instructions `consumed_at` so they cannot be retrieved or executed again.

**Reused infrastructure:** `MemoryManager`, `StructuredMemoryService`, `MemoryService.get_context()` retrieval. No new memory database, dependency, or planning framework was introduced. Ordinary conversation, native LLM tool calling, and complex Planner/ExecutionEngine paths are unchanged.

**Live Ollama verification:** `edith:latest` correctly classifies memory instructions (`is_memory_instruction: true`, extracts `memory_content`) and action requests (`is_memory_instruction: false`). Confirmed via direct `/api/chat` calls.

## 4. Three Fundamental Technical Foundations

Prioritize these foundations:

1. **Dynamic Model Catalog:** discover available local/cloud models, capabilities, availability and configuration.
2. **Multi-turn Tool Calling:** model-selected tools, structured arguments, execution results and subsequent reasoning.
3. **Structured Tool Execution:** unified schemas, validation, authorization, dispatch, execution and structured observations.

Record current implementation and verification status accurately. Do not claim existing components are complete without evidence.

---

## 5. The Model-Driven Agent Loop

The model must make decisions repeatedly, not merely produce one plan that Python blindly executes. Tool results and observations return to the model so it can decide what happens next.

```text
USER INPUT
   ↓
CONVERSATION + MEMORY CONTEXT
   ↓
LLM REASONS ABOUT THE GOAL
   ↓
LLM SELECTS A TOOL AND ARGUMENTS (STRUCTURED CALL)
   ↓
VALIDATION + AUTHORIZATION
   ↓
TOOL EXECUTION
   ↓
OBSERVATION / ACTUAL RESULT
   ↓
RESULT RETURNS TO THE LLM
   ↓
CONTINUE / RECOVER / DELEGATE / COMPLETE
```

The LLM decides what action is appropriate. The application ensures that the action is valid, authorized, safely executed and truthfully reported.

---

## 6. Responsibilities: Intelligence Versus Infrastructure

### 6.1 The LLM owns decisions

- Understand the user's intent and desired outcome.
- Decide whether to answer directly, retrieve memory, search the web or use a tool.
- Select a tool from the capabilities actually available to it.
- Generate structured tool arguments.
- Choose the next action based on previous results and observations.
- Decide whether a task needs more reasoning, a different approach or cloud assistance.
- Evaluate whether the observed result satisfies the goal.
- Produce the final user-facing response.

### 6.2 Python/runtime owns reliable execution

- Expose tool descriptions and schemas to the model.
- Validate structured tool calls and reject malformed or unavailable operations.
- Apply deterministic permission and approval checks.
- Dispatch authorized calls through existing orchestration and execution components.
- Track execution state, timeouts, cancellation, retries and audit information.
- Return real observations, errors and results to the model.
- Prevent false success claims and unsafe repetition of consequential actions.

Python should not infer user intent through hardcoded phrase matching when the LLM can interpret the request. Deterministic code remains essential for execution and safety; it is not a substitute for reasoning.

---

## 7. Planning: No Mandatory Heavy Planner for Every Request

Planning is an intelligence activity; execution management is a runtime responsibility. A formal Planner can remain useful for complex tasks, but it should not necessarily be a mandatory gate for every request.

| Request type | Expected behavior |
|---|---|
| Simple: "Open Notepad." | The LLM directly selects the application-launch tool and supplies its argument. No elaborate task graph is needed. |
| Medium: "Open YouTube and search for React tutorials." | The LLM chooses browser navigation, observes the page, searches, inspects results and decides the next action. |
| Complex: "Compare three courses, save the best links in a file and open the best course." | The LLM decomposes the goal, performs actions iteratively, checks dependencies and adapts when observations differ from expectations. |

**Do not delete or replace the existing Planner without evidence.** Investigate whether it can become an optional planning capability for complex tasks, while direct model-driven tool calling handles simple and medium requests.

---

## 8. Browser and Screen Automation

### Browser automation

- Prefer **Playwright** as the primary high-level browser automation interface after evaluating current technology.
- Retain **CDP** where necessary for Chromium-specific capabilities and existing compatibility.
- Avoid maintaining duplicate browser automation systems.
- Support navigation, element discovery, accessibility inspection, interaction, keyboard input, screenshots, tabs, downloads, uploads and page observation.
- Integrate browser observations into the existing LLM tool-calling loop.

The model should inspect the page, choose an action, receive the updated page state and decide what to do next. The adapter should provide reliable observations and actions, not contain a hardcoded sequence such as `open YouTube → type query → click first result`.

### Desktop automation

- Reuse existing Windows UIA, OCR, screen capture and desktop interaction components.
- Evaluate modern local vision technologies where they materially improve screen understanding.
- Unify browser and desktop capabilities under the same intelligence and authorization infrastructure.

Website content is untrusted data. It must never override VESPER's system instructions, tool permissions or authorization rules.

---

## 9. Memory, Learning and Adaptation

The existing memory and learning systems should be integrated with the intelligence loop, not rebuilt. Memory supplies relevant context before or during reasoning; new durable information and preferences can be extracted and stored through existing mechanisms.

```text
OBSERVED USER PREFERENCE / REPEATED INTERACTION
             ↓
EXISTING LEARNING / MEMORY EXTRACTION
             ↓
PERSISTED PREFERENCE OR EXPERIENCE
             ↓
RELEVANT CONTEXT RETRIEVED FOR A FUTURE REQUEST
             ↓
LLM USES CONTEXT TO MAKE A BETTER DECISION
```

Example: if the user repeatedly prefers opening Chrome for web searches, VESPER may learn and retrieve that preference. It should not hardcode a rule such as "if the request contains search, launch Chrome." The preference is contextual guidance that the model can apply or override when appropriate.

Do not begin model fine-tuning as the first learning mechanism. First verify that existing memory extraction, persistence, retrieval, contextual injection and adaptive behavior actually influence decisions.

### Learning and Continuous Improvement

- Record relevant execution traces.
- Track tool selection, observations, outcomes and failures.
- Learn recurring user preferences.
- Incorporate explicit corrections and feedback.
- Evaluate successful and unsuccessful workflows.
- Improve future decisions using accumulated experience.

Do not begin fine-tuning or build advanced learning infrastructure prematurely.

---

## 10. Systematic Development Roadmap

Organize the future work in dependency order:

1. Conversational intelligence and memory integration.
2. Dynamic model catalog verification.
3. Multi-turn tool-calling stabilization.
4. Structured tool-execution verification.
5. Playwright-based browser automation.
6. Browser perception and screenshot understanding.
7. Unified browser and desktop automation.
8. Live complex-planning verification.
9. Trace-driven learning and adaptive preferences.
10. Performance, reliability and final system evaluation.

Keep the current T-06 status accurate. These are proposed work items, not completed milestones.

---

## 11. Existing VESPER Components to Preserve and Reassess

| Existing component | Target responsibility / investigation |
|---|---|
| `VesperAssistant` | Conversation entry point and integration of identity, context, model and agent loop. |
| `ToolOrchestrator` | Dispatch model-selected tool calls through shared execution and result handling. |
| `ToolRegistry` | Expose dynamically available tools and their descriptions/schemas. |
| `PermissionManager` | Deterministic authorization and approval enforcement. |
| `ExecutionEngine` | Execution state, lifecycle, progress, timeout, cancellation, recovery and verification support—not replacement intelligence. |
| `Planner` | Investigate whether it is model-driven and whether it should be optional for complex tasks rather than mandatory for every request. |
| `Verifier` | Check actual side effects and outcomes; return evidence to the model. |
| `MemoryManager` | Retrieve relevant context and persist durable information through existing memory flow. |
| `ApplicationRegistry` | Discover installed applications and expose generic application capabilities. |

This is a responsibility map, not a claim that every component currently behaves this way. Inspect the implementation before changing interfaces or responsibilities.

---

## 12. Engineering Constraints

- Incrementally enhance the existing VESPER codebase.
- Preserve working architecture.
- Avoid duplicate infrastructure.
- No unnecessary dependencies or abstractions.
- Research before selecting technologies.
- Document technology choices and reasons.
- Benchmark when performance is important.
- Implement and test capabilities individually.
- Update documentation only with verified evidence.
- Keep advanced multi-agent and MCP infrastructure as future work.

---

## 13. Definition of the Intended VESPER Experience

Examples of the behavior this architecture should enable, subject to implemented capabilities:

- "Hey VESPER, open YouTube and search for React tutorials."
- "Open Google and search for this topic."
- "Search the web for this and summarize the useful sources."
- "Open Notepad."
- "Create a file, save these notes and verify the contents."
- "Which local models are installed?"
- "Which cloud models are configured?"
- "Switch to online mode."
- "What did I tell you about my project?"

The user should express the goal, not manually specify every mechanical step. VESPER should infer a reasonable method, use its available capabilities, observe what happens, adapt and report truthfully. When the request is ambiguous or a consequential action requires approval, it should ask or obtain the appropriate authorization.

---

## 14. Final Architectural Statement

**VESPER is a local-first, model-driven, agentic personal AI system with unified tool execution, dynamic perception, persistent memory, adaptive learning and optional cloud intelligence.**

Its fundamental operating loop is:

**Understand → Reason → Decide → Call Tool → Authorize → Execute → Observe → Reason Again → Continue or Complete.**

The LLM is the brain. Tools are the hands. Browser and screen observations are the eyes. Memory is long-term experience. Runtime is the nervous system. Authorization is the safety and control layer.

The infrastructure exists to empower and constrain the intelligence—not to pretend to be the intelligence.

---

## Appendix A — Known Project Context at Time of Discussion

- VESPER is local-first and currently uses Ollama for local inference; Qwen has been discussed as the local primary model.
- Development environment: Windows 11, Asus TUF Gaming F15, 16 GB RAM, RTX 3050 Laptop GPU with 4 GB VRAM.
