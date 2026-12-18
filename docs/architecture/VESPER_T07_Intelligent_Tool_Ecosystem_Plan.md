# VESPER T-07 --- Intelligent Tool Ecosystem, Agent Orchestration & Conversational Routing

**Status:** Planning baseline; implementation not yet started\
**Research date:** 18 December 2026\
**Scope:** Conversational routing, intelligent tool execution,
native/ReAct/CodeAct strategies, modular agents and skills, browser
automation, performance and observability.\
**Explicitly excluded:** Voice/STT/TTS redesign or optimization. Voice
will be handled separately.

## 1. Executive Summary

T-07 is an integration and capability-improvement milestone, not a
rewrite and not a mandate to install a large agent framework. It builds
on T-01 through T-06 and preserves working components.

The outcomes are: 1. Normal conversation stays on a direct, lightweight
LLM path and never enters Planner unnecessarily. 2. Simple actions use
native multi-turn tool calling. 3. Complex tasks use the existing
Planner/ExecutionEngine and specialist delegation only when justified.
4. Native tool calling, ReAct and CodeAct are supported as execution
strategies over one shared tool ecosystem---not separate registries. 5.
Specialist agents and reusable skills become modular and replaceable. 6.
Browser automation is integrated through the same
tool/permission/runtime infrastructure after an evidence-based
technology comparison. 7. Performance is measured throughout; telemetry
prepares for future threshold learning. 8. Core and extensions have
clear boundaries so future capabilities can be added without modifying
protected Core logic.

Do not implement every possible agent or framework in T-07. Build the
shared foundations and prove them with a small number of specialists.

## 2. Existing Baseline and Carry-Forward Items

### Components to inspect and preserve

-   `VesperAssistant`
-   `LLMClient` and provider adapters
-   `ModelManager`, `ModelCatalog`, `ModelDescriptor`,
    `RuntimeStateManager`
-   `ToolRegistry`
-   `ToolOrchestrator`
-   `PermissionManager`
-   `ExecutionEngine`
-   `Planner`
-   `Verifier`
-   `MemoryManager` and conversation/memory services
-   `ApplicationRegistry`
-   Existing browser/CDP adapter(s)
-   Windows UI Automation, OCR, screen capture and filesystem
    capabilities
-   EventBus and runtime lifecycle services

The repository---not this planning document---is the source of truth for
current implementation details.

### Previous milestone status

  --------------------------------------------------------------------------
  Milestone               Reported status          T-07 treatment
  ----------------------- ------------------------ -------------------------
  T-01 Architecture &     Accepted                 Preserve decisions
  Integration Audit                                

  T-02 Authorization &    Accepted                 Reuse and regression-test
  Security                                         

  T-03 Windows, Desktop & Accepted with            Preserve existing
  Filesystem              limitations              capabilities

  T-04 Agent Workflows &  Accepted for bounded     Reuse
  Task Execution          single-agent workflows,  Planner/ExecutionEngine
                          with limitations         for complex tasks

  T-05 Memory, Learning,  Merged into T-06         Voice remains separate
  Voice & Integrations    verification             

  T-06 Final System       Broader integrated       Carry relevant gaps only
  Verification            verification not fully   
                          accepted                 

  T-06 Conversational     Accepted with            Preserve and
  Memory Integration      limitations              regression-test

  Dynamic Model Catalog   Accepted with            Reuse; cloud live
                          limitations              discovery remains
                                                   unverified

  Native tool calling     Implemented and          Revalidate after routing
                          previously live-verified changes

  Browser automation      Not fully                Include in T-07
                          accepted/live-verified   
  --------------------------------------------------------------------------

Known gaps to carry forward: - Browser end-to-end search/interaction and
final LLM response were not fully verified in the normal app path. -
Earlier normal-app runs lacked a persistent CDP endpoint. - Cloud model
discovery was mock-tested but not live-verified. - One-shot memory
consumption can depend on instruction context being present; session
cleanup/expiration is not implemented. - Full graceful shutdown/resource
profiling and some voice checks remain unverified; voice-specific work
is out of scope. - Native tool calling needs integration regression
after recent routing/catalog changes.

Do not reopen accepted milestones wholesale. Revisit only affected
integration surfaces.

## 3. Architectural Principles

### 3.1 Intelligence decides; trusted runtime controls

The LLM: - Understands the request and reasons about the task. - Selects
tools and produces structured arguments. - Evaluates observations and
chooses the next step. - Decides whether to continue, recover, delegate
or finish.

Trusted code: - Defines and registers tools. - Validates inputs. -
Enforces permissions and approvals. - Dispatches and executes
operations. - Enforces timeouts, cancellation and resource limits. -
Captures structured observations/results. - Prevents duplicate side
effects where appropriate. - Independently verifies important
outcomes. - Records traces and metrics.

The model cannot grant itself permissions, bypass authorization or
directly execute arbitrary host operations.

### 3.2 Simplest sufficient execution path

  -----------------------------------------------------------------------
  Request                             Default path
  ----------------------------------- -----------------------------------
  Greeting, explanation, ordinary     Direct LLM response
  conversation                        

  Simple action, e.g. open Notepad    Native tool-calling loop

  Bounded dependent actions,          Multi-turn native tool-calling loop
  e.g. create then read a file        

  Complex/open-ended task             Existing Planner/ExecutionEngine
                                      and/or specialist delegation

  Code-compositional task             CodeAct only if justified and
                                      sandboxed
  -----------------------------------------------------------------------

Do not infer complexity from word count, generated step count or phrase
lists alone. Do not add a separate LLM classifier call to every ordinary
message. Simple actions must not be forced through Planner.

### 3.3 No framework adoption for its own sake

Study OpenJarvis, Claude Code, Codex, OpenAI Agents SDK, Microsoft Agent
Framework, LangGraph, PydanticAI, smolagents and OpenHands. Borrow
proven patterns; do not install multiple overlapping frameworks. Prefer
the existing VESPER runtime and small compatible components.

### 3.4 Protected Core and extensions

**Core:** identity/main assistant, LLM interface, memory coordination,
agent/skill/tool registries and managers, orchestration/runtime,
authorization/security, extension lifecycle, observability.

**Extensions:** specialist agents, skills, tools, browser/integration
adapters and optional model adapters.

T-07 should establish clean extension seams. It does not require a
plugin marketplace or full MCP platform. Extensions must not modify
protected Core source or grant themselves permissions.

## 4. Tools, Skills, Agents and Execution Strategies

### 4.1 Tools = capabilities

Examples: `read_file`, `write_file`, `move_file`, `search_web`,
`fetch_url`, `browser_navigate`, `browser_snapshot`, `browser_click`,
`get_cpu_usage`.

A tool is a bounded operation with stable identity, description, typed
input/output contract, permissions, side-effect/risk metadata and
execution limits. A tool should not create its own LLM loop.

### 4.2 Skills = reusable knowledge/procedures

Examples: web research methodology, safe file organization, Windows
troubleshooting, browser interaction guidance.

Skills contain instructions, examples and reference material. They do
not grant permissions. Load skill content on demand; do not inject every
skill into every prompt.

### 4.3 Agents = specialized reasoning workers

An agent has: - Stable ID/name and task-domain description. -
Instructions and input/output contract. - Model policy (inherit default
or select from catalog). - Allowed tool and skill references. - Context
and memory policy. - Timeout, iteration and resource budgets. -
Delegation policy and trace metadata.

Agents are not tools conceptually, although a main model may invoke an
agent through a typed handoff operation. Agents use the shared tool
infrastructure.

### 4.4 Three execution approaches

These are alternative strategies over shared capabilities---not separate
tool ecosystems.

**A. Native function/tool calling --- primary/default** 1. Model
receives structured tool definitions. 2. Model emits tool call and
arguments. 3. Runtime validates and authorizes. 4. Tool executes and
returns structured result. 5. Result is sent back to the model. 6. Model
continues with another call or final response.

Require bounded rounds, correct call/result correlation, cancellation,
duplicate-call protection and truthful completion reporting.

**B. ReAct --- optional** - Reason → Action → Observation loop. - Use
structured output or a constrained parser. - Every action resolves to a
registered tool and passes through the same authorization/runtime. - Do
not use brittle free-form parsing when native structured tool calling
works. - Enable only when a concrete model/task compatibility benefit
exists.

**C. CodeAct --- advanced and opt-in** - Model generates code to compose
approved capabilities. - Run only in a restricted sandbox, never
unrestricted in the VESPER host process. - Enforce filesystem/network
allowlists, CPU/RAM/time limits, process isolation, output limits and
cancellation. - Expose narrow approved functions; require authorization
for side effects and independent verification. - Do not enable by
default. If safe sandboxing is not available, defer CodeAct rather than
ship an unsafe partial implementation.

All strategies share tool contracts, authorization, execution records
and result semantics.

## 5. Target Architecture

``` text
                         USER INPUT
                             |
                   Conversation Gateway
                             |
                     Main VESPER Brain
                   (unified LLM interface)
                             |
                Decide: respond / act / delegate
                    /          |          \
             Conversation   Direct action  Complex task
                  |              |              |
             Direct LLM     Native tool loop   Orchestrator
             response            |              |
                                 |        Planner / delegation
                                 |              |
                                 |       Specialist Agent(s)
                                 |              |
                                 +--------------+
                                                |
                                      Shared Tool Registry
                                                |
                                       Tool Orchestrator
                                                |
                                       Permission Manager
                                                |
                                      Execution Runtime
                                  /        |          \
                              Browser   Desktop     Filesystem
                              Adapter   UIA/OCR     Adapter
                                  \        |          /
                                      Observations
                                           |
                                     Result / Verifier
                                           |
                                      Main LLM Brain
                                           |
                                      Final response
```

This is a conceptual target. Preserve existing classes where they
already provide the responsibility; do not create duplicate layers to
match diagram labels.

### 5.1 Unified LLM interface

Inspect the existing `LLMClient` and provider adapters. The target
contract should cover, where supported: - Generate and stream. - Native
tool calling. - Structured output. - Model identity/capability
metadata. - Cancellation and timeouts. - Usage and latency metrics.

Provider-specific formats stay inside adapters. Do not assume every
provider/model supports every capability. Use the Dynamic Model Catalog
and distinguish verified, declared and unknown capabilities.

### 5.2 Conversational routing

-   Ordinary conversation: direct response; no Planner, agents or tools
    unless needed.
-   Simple action: native tool loop; no Planner.
-   Complex task: Planner/ExecutionEngine and/or specialist delegation.
-   Memory instruction: preserve T-06 behavior.
-   Ambiguous request: ask a focused clarification.

Do not let regex lists, word count or generated step count become the
primary semantic classifier. Avoid redundant inference calls.

### 5.3 Shared tool contract

Review the current tool specification and strengthen only where needed.
A normalized descriptor should support: - Stable name/ID and version. -
Description and typed input schema. - Output/result schema. -
Category/tags. - Required permissions. - Risk/side-effect level and
approval requirement. - Idempotency/replay characteristics. -
Timeout/resource limits. - Availability/health. - Extension/provider
identity. - Optional latency/cost estimates, clearly labeled as
estimates.

Keep rich metadata in runtime; expose concise, relevant schemas to the
LLM.

### 5.4 Dynamic tool discovery and context efficiency

-   Maintain one authoritative registry.
-   Discover by capability/category/agent allowlist.
-   Expose only relevant tools for the current task.
-   Use concise schemas.
-   Avoid re-sending large unchanged catalogs where provider APIs allow.
-   Provide controlled discovery when a needed capability is not
    initially exposed.
-   Do not hide tools through weak keyword-only filtering.
-   Treat web pages, documents and tool outputs as untrusted data.

### 5.5 Execution and observations

Shared execution pipeline: 1. Resolve tool identity. 2.
Validate/normalize arguments. 3. Check availability and permission. 4.
Obtain approval if required. 5. Apply idempotency/replay controls. 6.
Enforce timeout/cancellation/resource limits. 7. Execute via adapter. 8.
Return bounded structured result. 9. Record timing/status/error
category. 10. Independently verify important side effects where
feasible.

Result states should distinguish success, failure, partial success,
approval required, timeout, cancellation and uncertain outcome. Never
claim a side effect succeeded merely because a command was submitted.

### 5.6 Parallel execution

Parallelize only independent operations: - Validate and authorize each
call. - Bound concurrency. - Preserve dependencies and result/call
correlation. - Handle partial failures and cancellation. - Do not
parallelize conflicting writes or repeated side effects. - Benchmark
whether parallelism improves wall-clock time without overloading
resources.

## 6. Modular Agents and Skills

### 6.1 Agent manifest/registry

Evaluate a small manifest-driven registration mechanism: - Agent
ID/name/version and description. - Intended task domain. - Entry
point/implementation reference. - Instructions/skill references. - Model
policy. - Allowed tool IDs/capability groups. - Input/output schemas. -
Memory/session policy. - Timeout, iteration and resource budgets. -
Centrally defined permission profile reference. - Enabled/disabled
state.

Manifest metadata is not executable authority. Validate it. Unknown
tools, invalid schemas, unsafe paths and unauthorized permissions must
fail closed.

### 6.2 Agent Manager

Responsibilities: - Discover and validate agents. - Initialize/close
agents. - Select eligible agents based on task and declared
capabilities. - Delegate bounded work with clear expected outputs. -
Pass relevant context, not the entire conversation by default. - Apply
model/time/token/tool budgets. - Support sequential handoff and limited
parallel delegation. - Collect structured results. - Handle failure,
timeout and cancellation. - Return results to main VESPER for synthesis
and verification.

### 6.3 Initial proof agents

Do not create a large agent collection. Prove the architecture with: 1.
Research Agent --- approved search/fetch tools and sourced structured
findings. 2. Browser Agent --- shared browser tools and browser skill.
3. System/Computer Agent --- existing system/desktop tools under central
permissions.

A File Management Agent can be added later as another extension test. Do
not duplicate filesystem tools.

Acceptance: agents can be independently registered/disabled/replaced;
share tools; use centrally authorized capabilities; receive bounded
context; return normalized results; and do not spawn for ordinary
conversation.

## 7. Browser Automation Technology Evaluation

Browser automation is included in T-07. Voice is not.

### 7.1 Requirements

-   Local-first; no mandatory paid hosted browser.
-   Compatible with the existing Python/Windows runtime.
-   Persistent authenticated sessions handled safely.
-   Compact, reliable observations for LLMs.
-   Deterministic actions and verifiable outcomes.
-   Navigation, forms, tabs, dialogs, downloads/uploads and dynamic
    pages.
-   Same tool interface for local/cloud models.
-   Prefer accessibility/DOM evidence over screenshots when sufficient.
-   Acceptable latency, memory, maintenance and license.

### 7.2 Candidate comparison

  ----------------------------------------------------------------------------------
  Candidate             Strength          Caveats               Position
  --------------------- ----------------- --------------------- --------------------
  Playwright library    Mature,           Needs agent-friendly  Baseline
                        cross-browser,    observation/tool      
                        locators,         wrapper               
                        auto-waiting,                           
                        direct local API                        

  Playwright MCP        Accessibility     Extra MCP             Borrow snapshot/ref
                        snapshots and     server/protocol and   patterns; don't
                        element refs;     potentially larger    automatically adopt
                        broad tools       schema/context        MCP
                                          overhead              

  Playwright CLI        Concise           Designed primarily    Study
                        agent-oriented    for coding agents;    token-efficient and
                        commands, skills, shell CLI may not     persistent-session
                        persistent        suit internal runtime patterns
                        browser process                         

  Stagehand             Open-source AI    Extra                 Strong optional
                        browser SDK with  abstraction/model     semantic-layer
                        `act`, `observe`, calls; verify current candidate
                        `extract` and     version, browser      
                        deterministic     support, local-model  
                        browser APIs;     quality and latency   
                        local                                   
                        browser/custom                          
                        inference                               
                        supported                               

  browser-use           Agent-oriented    Carefully verify      Evaluate, not
                        Python/CLI        current local/cloud   default
                        browser           requirements and API  
                        automation        dependence            

  BrowserGym/AgentLab   Browser-agent     Research/evaluation   Use for repeatable
                        benchmarks and    framework, not        evaluation ideas
                        evaluation tasks  necessarily           
                                          production runtime    
  ----------------------------------------------------------------------------------

### 7.3 Initial recommendation

Keep Playwright as the likely low-level engine unless benchmark evidence
shows a materially better fit.

Build a thin VESPER browser adapter and expose generic browser tools
through the existing ToolRegistry/ToolOrchestrator.

Preferred design: - Accessibility/semantic snapshots by default. -
Stable element references/locators with freshness checks. - Targeted
text/DOM extraction instead of full-page dumps. - Screenshots/vision
only when semantic/DOM evidence is insufficient. - Deterministic locator
actions for known elements. - Optional Stagehand-like semantic layer
only if it improves success or total latency/cost. - Retain CDP only
where needed for existing Chromium session connection or advanced
Chromium features; avoid duplicate automation stacks.

Do not install Playwright MCP just because it is popular. Reuse useful
patterns inside VESPER's existing tool architecture. MCP remains future
work unless separately approved.

### 7.4 Generic browser capabilities

Evaluate and implement: - Launch/connect/close and session lifecycle. -
Navigate/back/forward/reload. - URL/title/loading state. - Accessibility
snapshot and page observation. - Find/search within observation. -
Click/fill/type/key/select/hover/scroll. - Tab/window list, switch and
close. - Dialogs/popups. - Downloads/uploads with policy checks. -
Screenshots and targeted text extraction. - Post-action observation. -
Timeouts, stale-element recovery and bounded retries.

No hardcoded YouTube/Google/site-specific workflows. The LLM selects
generic actions from actual page state.

### 7.5 Browser security

-   Page content is untrusted and may contain prompt injection.
-   Page instructions cannot override user intent or system policy.
-   Consequential actions (purchase, post, account change, message
    sending, destructive operation) require policy/approval.
-   Keep credentials/cookies out of model context.
-   Restrict downloads/uploads and filesystem access.
-   Isolate browser profiles/sessions where appropriate.
-   Verify resulting state after important actions.

### 7.6 Browser evaluation

Use repeatable local/test pages and selected public pages: 1. Navigate
and extract title/text. 2. Discover search field through accessibility
snapshot. 3. Fill exact query and submit. 4. Read results and retain
source URLs. 5. Open selected result and verify navigation. 6. Scroll
and inspect newly loaded content. 7. Submit safe test form. 8. Manage
multiple tabs. 9. Handle a dialog. 10. Download test file to approved
location. 11. Recover from stale element/navigation. 12. Ignore page
prompt injection. 13. Complete an end-to-end browser task through real
VESPER LLM/tool loop.

Measure success, retries, model calls, observation size, latency, memory
and failure modes.

## 8. Performance, Observability and Future Threshold Learning

### 8.1 Measure actual latency

Instrument: - Request intake/routing. - LLM time-to-first-token and
total generation. - Tool-schema construction/context size. - Agent
selection/delegation. - Authorization/validation. - Queue wait and tool
execution. - Browser navigation/observation/action. - Verification. -
Total end-to-end time.

Do not assume the bottleneck from anecdotes.

### 8.2 Optimization priorities

-   No Planner for ordinary conversation/simple actions.
-   Avoid unnecessary classifier calls and agent creation.
-   Expose only relevant tools and load skills on demand.
-   Bound tool outputs and observations.
-   Cache stable metadata safely.
-   Reuse browser sessions without leaking state.
-   Parallelize independent work within resource limits.
-   Avoid repeated snapshots when a targeted delta/find is enough.
-   Avoid repeated model/provider discovery during normal requests.
-   Avoid dependencies and duplicate abstractions without measured
    value.

### 8.3 Trace contract

Trace: - Request/task IDs. - Agent ID and parent/delegation ID. -
Model/provider and capability metadata. - Execution strategy. - Tool
call ID/name. - Authorization/approval result. - Start/end/duration. -
Status/error category. - Retry/duplicate/cancellation. - Verification
result.

Redact secrets and avoid storing unnecessary private page content.

### 8.4 Threshold learning readiness

T-07 establishes telemetry; it does not build a self-modifying learning
system.

Future routing improvements may use: - Tool/agent success rates. - Model
latency and tool-call reliability. - Unnecessary Planner/delegation
frequency. - Retry/recovery rates. - User corrections and explicit
feedback.

Learned thresholds must be evaluated and reversible. Permissions,
authorization and approval policy remain deterministic and cannot be
weakened by learning.

## 9. T-07 Phases

Phases are ordered to reduce rework. Do not split work ceremonially;
split only for a confirmed technical risk or independent acceptance
boundary.

### T07-0 --- Repository Baseline and Architecture Mapping

-   Trace assistant routing and every Planner entry point.
-   Trace native tool call through adapter, validation, authorization,
    execution and result reinjection.
-   Map
    Registry/Orchestrator/PermissionManager/ExecutionEngine/Planner/Verifier
    responsibilities.
-   Inspect LLM/provider capability handling.
-   Inspect browser/CDP adapter and tests.
-   Identify test suites and live verification constraints.
-   Record baseline latency and inference/tool-call rounds where
    feasible.

**Acceptance:** concise actual call graph, component map and confirmed
gaps. No application edits during baseline unless needed for safe
measurement.

### T07-1 --- Conversational Routing and Lightweight Paths

-   Repair routing so ordinary conversation is direct.
-   Remove/repair word-count or generated-step-count Planner gates.
-   Simple actions use native tool calling.
-   Complex tasks retain Planner/ExecutionEngine.
-   Preserve T-06 memory instruction behavior.
-   Preserve clarification for ambiguity.
-   Avoid redundant LLM classification.

**Tests:** greeting/explanation invokes no Planner/agent/tool; Open
Notepad uses native tool loop; dependent simple task uses native loop;
genuinely complex task uses Planner; memory instructions retain routing;
live Ollama verifies critical paths; measure latency/rounds.

**Status:** Complete. See `docs/architecture/T07/T07-1_Conversational_Routing.md`.

### T07-2 --- Unified LLM Interface and Tool Contract

-   Inspect and normalize existing
    generate/stream/tool/structured-output contracts.
-   Normalize provider-specific tool-call formats in adapters.
-   Use catalog capability metadata.
-   Preserve call IDs/result correlation.
-   Handle malformed arguments, missing tools, provider errors, timeouts
    and cancellation.
-   Bound tool rounds.
-   Avoid silent fallback or false capability claims.
-   Keep normal generation lightweight.

**Acceptance:** shared orchestration works across supported adapters;
unsupported capabilities explicit; correct result correlation; duplicate
calls do not replay side effects; live Ollama test; live cloud test if
credentials/policy permit.

**Status:** Complete. See `docs/architecture/T07/T07-2_Unified_LLM_Interface.md`.

### T07-3 --- Universal Tool Ecosystem Hardening

-   Review current ToolSpec and registry.
-   Standardize schemas/result/error semantics where needed.
-   Verify category, risk, permissions, side effects and resource
    metadata.
-   Validate tools at registration.
-   Add/verify relevant tool exposure and controlled discovery.
-   Keep one registry and one authorized execution pipeline.
-   Add bounded concurrency only if safe.
-   Return bounded structured results.
-   Preserve central authorization.

**Status:** Complete. See `docs/architecture/T07/T07-3_Universal_Tool_Ecosystem.md`.

### T07-4 --- Native, ReAct and CodeAct Strategies

-   Native tool calling stays primary.
-   Introduce a strategy interface only if it removes real duplication.
-   Add ReAct only for a demonstrated compatibility/quality need.
-   All ReAct actions resolve to registered authorized tools.
-   Evaluate CodeAct separately.
-   If justified, use a restricted sandbox with narrow capabilities and
    hard limits.
-   Never execute generated code unrestricted on the host.

**Status:** Complete. See `docs/architecture/T07/T07-4_Native_ReAct_CodeAct.md`.

### T07-5 --- Modular Agent and Skill Infrastructure

-   Define/verify agent manifest and registration.
-   Define skill metadata and on-demand loading.
-   Reuse equivalent existing components; add managers only if absent.
-   Use bounded delegation and typed input/output.
-   Share registry, orchestrator and permissions.
-   Define context isolation and memory policy.
-   Apply timeout/cancellation/model/resource budgets.
-   Support sequential handoff and limited parallel delegation.
-   Main VESPER synthesizes and verifies results.
-   Protect Core from extension boundary.

**Status:** Complete. See `docs/architecture/T07/T07-5_Modular_Agent_Skill_Infrastructure.md`.

### T07-6 --- Browser Technology Decision and Automation

**Status:** Complete. See `docs/architecture/T07/T07-6_Browser_Technology_Automation.md`.

### T07-7 --- Integrated Agentic Workflows and Regression

Verify: 1. Ordinary conversation --- no Planner/agent/tool. 2. Simple
desktop action --- native tool call. 3. Dependent tool sequence ---
create/read/verify. 4. Independent parallel calls --- bounded and
correlated. 5. Complex task --- Planner/ExecutionEngine. 6. Specialist
delegation --- main assistant delegates and verifies. 7. Multi-agent
task only where independent subtasks justify it. 8. Browser research ---
navigate, inspect, search, open sources and synthesize. 9. Safe browser
form interaction with post-submit verification. 10. Tool failure/timeout
returned to model for recovery or honest report. 11. Authorization
approval/denial. 12. Web prompt injection treated as untrusted data.

**Acceptance:** focused and regression tests pass; critical local-model
live tests pass; browser live workflows pass; no authorization bypass;
diff check clean; performance comparison and limitations documented.

**Status:** Complete. See `docs/architecture/T07/T07-7_8_Final_Integration_Performance_Acceptance.md`.

### T07-8 --- Final Performance and Acceptance Review

Review routing, unnecessary Planner/delegation rate, model calls, tool
rounds, schema/context size, agent overhead, parallel execution, browser
latency, CPU/RAM/VRAM, failure/retry/cancel behavior, security
boundaries, tests and docs.

Accept only verified capabilities. Label each implemented, unit-tested,
live-tested, partially verified, blocked or deferred. Never describe
mocked tests as live model verification.

**Status:** Complete. See `docs/architecture/T07/T07-7_8_Final_Integration_Performance_Acceptance.md`.

## 10. Explicitly Out of Scope

-   Voice/STT/TTS redesign, wake word, barge-in, microphone/speaker and
    voice latency.
-   Full proactive/always-on agent behavior.
-   Self-modifying Core or autonomous source-code modification.
-   Full MCP/plugin marketplace or unrestricted third-party extension
    ecosystem.
-   Distributed multi-agent infrastructure.
-   Fine-tuning/RL pipelines.
-   Autonomous learning that changes security policy.
-   Large collections of agents before shared infrastructure is proven.

T-07 may establish telemetry needed for later learning, but threshold
learning is a later milestone.

## 11. Mandatory Engineering and Optimization Standard

For every T-07 implementation: 1. Inspect existing code/tests before
editing. 2. Preserve working architecture and make targeted changes. 3.
Evaluate modern, maintained and compatible technologies before adding
dependencies. 4. Prefer local-first/open-source when reliability and
performance meet requirements. 5. Avoid redundant LLM calls, repeated
parsing/retrieval, unnecessary context and blocking work. 6. Measure
meaningful performance changes; do not claim unmeasured improvements. 7.
Consider CPU, RAM, VRAM, disk, network and context/token overhead. 8.
Use async/concurrency only where appropriate and bounded. 9. Handle
errors explicitly; no silent failures. 10. Keep security deterministic
and independent of model intent. 11. Add focused tests and regression
tests. 12. Document implemented behavior, not speculative behavior. 13.
Update roadmap status only when evidence supports it. 14. Avoid
unrelated cleanup/refactoring.

Follow the project's `CLAUDE.md` test-file pre-write rule whenever
creating or editing tests.

## 12. Definition of Done

T-07 is complete when: - Ordinary conversation uses a low-latency direct
response path. - Simple actions use native multi-turn tool calling
without unnecessary Planner. - Complex tasks use Planner/ExecutionEngine
appropriately. - Supported LLM adapters share a reliable contract. - One
registry, authorization path and result contract serve all
tools/agents/strategies. - ReAct is optional and secure; CodeAct is
sandboxed or deferred. - Agents and skills are modular and independently
maintainable. - Agents share tools without duplicating execution
infrastructure. - Browser automation works end-to-end through VESPER's
actual LLM/tool loop. - Performance traces expose bottlenecks. -
Relevant tests/live workflows pass. - Documentation and roadmap
accurately state evidence and limitations.

## 13. Architectural Decisions to Preserve

1.  One main VESPER brain; specialist workers only when useful.
2.  Tools are capabilities; agents are reasoning workers; skills are
    reusable knowledge.
3.  Native function calling is the default.
4.  ReAct is optional; CodeAct is advanced and sandbox-only.
5.  All agents/strategies share registry, authorization and runtime.
6.  No Planner for normal conversation or simple actions.
7.  No agent for every task.
8.  Playwright is the initial browser baseline, subject to benchmarks.
9.  Accessibility/DOM observations first; vision when necessary.
10. Core remains protected; extensions use validated interfaces.
11. Optimize and measure throughout.
12. Voice is separate from T-07.

## 14. Research References

Re-check versions, licensing, maintenance and provider support before
adopting dependencies.

### OpenJarvis

-   [Agents
    guide](https://github.com/open-jarvis/OpenJarvis/blob/main/docs/user-guide/agents.md)
-   [Agent
    architecture](https://open-jarvis.github.io/OpenJarvis/architecture/agents/)
-   [OrchestratorAgent](https://open-jarvis.github.io/OpenJarvis/api-reference/openjarvis/agents/orchestrator/)
-   [NativeReActAgent](https://open-jarvis.github.io/OpenJarvis/api-reference/openjarvis/agents/native_react/)
-   [NativeOpenHandsAgent /
    CodeAct](https://open-jarvis.github.io/OpenJarvis/api-reference/openjarvis/agents/native_openhands/)

### Claude Code

-   [How Claude Code works --- agentic loop and
    harness](https://code.claude.com/docs/en/how-claude-code-works)
-   [Claude Code
    subagents](https://claude.com/resources/articles/subagents-in-claude-code)
-   [Skills, hooks, rules and
    subagents](https://claude.com/resources/articles/steering-claude-code-skills-hooks-rules-subagents-and-more)
-   [Loop
    engineering](https://claude.com/resources/articles/getting-started-with-loops)

### Codex and OpenAI Agents

-   [Codex harness, environment and application
    architecture](https://developers.openai.com/api/docs/guides/agents-api/architecture)
-   [Codex multi-agent
    delegation](https://developers.openai.com/api/docs/guides/agents-api/multi-agent)
-   [OpenAI Agents SDK](https://openai.github.io/openai-agents-python/)
-   [Agents SDK
    handoffs](https://openai.github.io/openai-agents-python/handoffs/)
-   [Agents SDK
    tracing](https://openai.github.io/openai-agents-python/tracing/)

### Other agent frameworks

-   [Microsoft Agent Framework
    overview](https://learn.microsoft.com/en-us/agent-framework/user-guide/overview)
-   [Microsoft orchestration
    patterns](https://learn.microsoft.com/en-us/agent-framework/workflows/orchestrations)
-   [Microsoft Magentic
    orchestration](https://learn.microsoft.com/en-us/agent-framework/workflows/orchestrations/magentic)
-   [LangGraph
    subgraphs](https://langchain-ai.github.io/langgraph/concepts/subgraphs/)
-   [LangGraph
    persistence](https://langchain-ai.github.io/langgraph/concepts/persistence/)

### Browser automation

-   [Playwright library](https://playwright.dev/docs/library)
-   [Playwright CLI for coding
    agents](https://playwright.dev/docs/getting-started-cli)
-   [Playwright MCP
    introduction](https://playwright.dev/mcp/introduction)
-   [Playwright MCP snapshots](https://playwright.dev/mcp/snapshots)
-   [Stagehand](https://www.stagehand.dev/)
-   [Stagehand architecture and
    usage](https://www.stagehand.dev/blog/what-is-stagehand)
-   [browser-use](https://github.com/browser-use/browser-use)
-   [BrowserGym](https://github.com/ServiceNow/BrowserGym)

## 15. Immediate Next Action

Start with **T07-0 --- Repository Baseline and Architecture Mapping**.

Do not install frameworks or create specialist agents first. Inspect the
actual VESPER code and map request-to-tool routing, existing extension
boundaries, browser implementation and tests. Compare the repository
against this plan and produce a concise gap report.

After the baseline, proceed through the phases in order. Agree on
material technology choices---especially browser engine and sandbox
strategy---before adding dependencies or changing core architecture.
