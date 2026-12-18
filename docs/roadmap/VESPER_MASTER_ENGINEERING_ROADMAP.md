# VESPER --- Master Engineering Roadmap

## Building a JARVIS-like personal AI computer agent

**Status:** Master roadmap\
**Roadmap:** IA-01 through IA-10\
**Project identity:** VESPER (repository remains EDITH)\
**Primary objective:** Build an intelligent personal assistant that can
understand the user's intentions, observe and understand the computer
environment, discover available capabilities, safely operate the
computer, complete complex tasks, verify outcomes and improve through
experience.

------------------------------------------------------------------------

## 1. Product vision

VESPER is not a chatbot with a collection of hardcoded commands, nor an
application launcher. It is an intelligent agent that sits between the
user and their digital environment.

The user should be able to communicate naturally with VESPER and ask it
to perform tasks such as:

-   Inspect the laptop and diagnose performance problems.
-   Discover, open and operate installed applications.
-   Notice newly installed applications and make them available through
    generic capabilities.
-   Inspect and manage processes, services, files and system resources.
-   Work with browsers, websites and authorized external services.
-   Create software projects, write code, run tests, debug and build
    applications.
-   Research, compare information and prepare useful outputs.
-   Run multi-step workflows, monitor progress and recover from
    failures.
-   Perform authorized background monitoring and notify the user about
    relevant events.
-   Accept requests from other authorized devices and operate the
    connected computer remotely.

The goal is broad, practical computer agency using the best capabilities
available in current technology. This is an ambitious target, not a
promise that present-day models can perform every computer task
flawlessly.

### Core operating loop

1.  Understand the user's intention.
2.  Gather relevant memory and conversation context.
3.  Observe the current environment.
4.  Reason about the goal and constraints.
5.  Plan the required steps.
6.  Discover and select appropriate capabilities.
7.  Check permissions and risk.
8.  Execute actions through the central execution infrastructure.
9.  Observe the actual results.
10. Verify whether the goal was achieved.
11. Record useful execution traces and feedback.
12. Respond, continue or request user input when necessary.

------------------------------------------------------------------------

## 2. Architectural principles

### 2.1 Preserve the existing VESPER foundation

The existing systems are valuable project assets. Do not rewrite or
casually replace:

-   Identity and personality.
-   Persistent memory, including structured and vector memory.
-   Voice interaction.
-   Speech-to-text and text-to-speech.
-   Existing model/provider connectivity.
-   Existing extension and security architecture.

New capabilities must integrate with existing interfaces wherever
practical.

### 2.2 Intelligence decides; infrastructure executes

The LLM/agent reasons about what should happen and selects capabilities.
The execution infrastructure validates, authorizes, dispatches and
executes the requested operation, then returns structured evidence.

The LLM must not be treated as proof that an action succeeded.

### 2.3 Generic capabilities, not hardcoded applications

Do not create a separate hardcoded tool for every ordinary application
operation.

Generic discovery, application resolution, process inspection,
launching, window management and desktop interaction should work across
applications. Specialized integrations may be added as optional
extensions when deeper application-specific semantics are needed.

A newly installed application should become discoverable through
system/environment inventory updates without requiring a source-code
change for generic operations.

### 2.4 Reuse before creating

Before creating another registry, executor, planner, verifier, event
bus, permission manager or memory component:

1.  Inspect the existing implementation.
2.  Confirm its actual runtime behavior.
3.  Identify missing interfaces or broken integrations.
4.  Reuse or repair it when appropriate.
5.  Create a new component only when a real architectural gap is
    established.

### 2.5 Security is foundational

Security must be designed into every execution path from the beginning
and hardened throughout the roadmap. The model must never be able to
grant itself permissions or bypass the executor.

### 2.6 Local-first, hybrid-capable

Prefer local execution and local models where practical. Cloud models
and external services may be optional capabilities. Model and task
routing must account for capability, latency, privacy, connectivity and
hardware constraints.

### 2.7 Evidence-based completion

A phase is not complete because code was written or a unit test passed.
Completion requires focused tests, documentation, live VESPER
verification and an independent review of the actual changes.

------------------------------------------------------------------------

## 3. Target architecture

The following is a conceptual target. It must be mapped onto the
existing EDITH architecture rather than implemented as a duplicate
framework.

``` text
                           USER
                    Voice / Text / Remote
                              |
                       VESPER CORE
                 Identity + Memory + Context
                              |
                    INTELLIGENCE CONTROLLER
                              |
                    REQUEST UNDERSTANDING
                              |
                    CONTEXT / OBSERVATION
                              |
                      TASK ORCHESTRATOR
                         /        \
                    PLANNER     MODEL ROUTER
                         \        /
                         AGENT RUNTIME
                              |
                       CAPABILITY DISCOVERY
                              |
                         TOOL REGISTRY
                              |
                         TOOL EXECUTOR
                              |
                    PERMISSION / POLICY
                              |
                       EXECUTION RUNTIME
                              |
           +------------------+------------------+
           |                  |                  |
        WINDOWS             DESKTOP            BROWSER
           |                  |                  |
       Processes          UI Automation      Web Automation
       Applications       Visual Control     Browser APIs
       Filesystem         Mouse / Keyboard   Web Services
       Terminal           Screenshots
       Hardware           Window Control
           |
     Development / Coding / Scripting
                              |
                       VERIFICATION
                              |
                         EVENT BUS
                              |
                     EXECUTION TRACES
                              |
                    EXPERIENCE / LEARNING
                              |
                            VESPER
```

------------------------------------------------------------------------

# 4. Ten-phase engineering roadmap

## IA-01 --- Research, Architecture Audit and Capability Mapping

**Objective:** Establish the actual state of the existing repository and
determine what must be reused, repaired, integrated or built.

### Research references

Study relevant concepts and implementations from:

-   OpenJarvis --- tool contracts, registries, executor, agent loop,
    model/agent abstractions and trace-driven learning.
-   OpenHands --- coding agents and development execution environments.
-   Model Context Protocol (MCP) --- standardized external tool
    discovery and invocation.
-   Microsoft Windows UI Automation --- semantic desktop interaction.
-   Computer-use agents --- visual observation and interaction.
-   LangGraph --- durable execution, checkpoints and human
    approval/interrupt patterns.
-   OSWorld --- real-application computer-use evaluation.

Use these as references, not as instructions to replace VESPER
wholesale.

### Repository audit

Inspect actual code and runtime behavior for:

-   Tool specifications and schemas.
-   Tool registry and discovery.
-   Tool orchestrator/executor.
-   Permission manager and policy enforcement.
-   Intelligence orchestration.
-   Planner, execution engine and verifier.
-   Event bus and task lifecycle.
-   Experience repository and trace capture.
-   Local and cloud model clients.
-   Model capability discovery.
-   Existing screen capture, OCR and desktop tools.
-   Filesystem, browser, terminal and system tools.
-   Extension manager and MCP bridge.
-   Existing tests, documentation and runtime configuration.

### Deliverables

-   Current architecture map.
-   OpenJarvis-to-VESPER component mapping.
-   Existing capability inventory.
-   Missing-capability report.
-   Duplicate-component report.
-   Runtime integration and permission-gap report.
-   Dependency map for IA-02 through IA-10.
-   Phase acceptance criteria.

**Exit criteria:** The project has an evidence-backed map of what
exists, what works, what is incomplete and what must be built. No
duplicate framework is introduced.

------------------------------------------------------------------------

## IA-02 --- Intelligence Controller and Orchestration Foundation

**Objective:** Establish or repair the central coordination lifecycle
for requests and tasks.

### Responsibilities

-   Receive and normalize user requests from existing voice/text
    interfaces.
-   Connect identity, memory and relevant context.
-   Coordinate model and agent invocation.
-   Manage task lifecycle and state.
-   Coordinate planning, tool calls, execution and verification.
-   Handle errors, retries and recovery policies.
-   Support progress reporting, cancellation and timeouts.
-   Publish meaningful execution events.
-   Preserve request/task identifiers across operations.

### Event lifecycle examples

``` text
USER_REQUEST_RECEIVED
CONTEXT_COLLECTION_STARTED
MODEL_SELECTED
AGENT_SELECTED
PLAN_CREATED
TOOL_CALL_STARTED
PERMISSION_REQUIRED
TOOL_CALL_COMPLETED
EXECUTION_FAILED
VERIFICATION_COMPLETED
TASK_COMPLETED
TASK_CANCELLED
```

### Deliverables

-   Unified request/task lifecycle.
-   Consistent execution state model.
-   Event integration.
-   Progress and cancellation support.
-   Error and timeout behavior.
-   Documentation and tests.

**Exit criteria:** A request can travel through a consistent, observable
orchestration lifecycle using existing systems and interfaces.

------------------------------------------------------------------------

## IA-03 --- Intelligence and Model Registry

**Objective:** Make VESPER aware of available inference models and their
verified capabilities.

### Model inventory

Track:

-   Model identity and version.
-   Provider and runtime.
-   Local or cloud availability.
-   Context capacity.
-   Supported modalities.
-   Tool/function-calling support.
-   Structured-output support.
-   Reasoning and coding capabilities.
-   Hardware/resource requirements.
-   Latency and availability.
-   Privacy/connectivity characteristics.

### Discovery sources

Support configured and available sources such as:

-   Ollama.
-   Existing cloud providers.
-   Other supported inference engines.
-   Future local inference runtimes.

### Capability verification

Do not trust provider metadata alone. Test advertised capabilities where
practical, especially tool calling and structured output. Track
advertised versus verified capabilities separately.

### Deliverables

-   Model registry or verified extension of the existing equivalent.
-   Dynamic model discovery and refresh.
-   Capability metadata.
-   Availability and health information.
-   Documentation and tests.

**Exit criteria:** VESPER can inspect its available models and make
routing decisions using reliable capability information.

------------------------------------------------------------------------

## IA-04 --- Model, Agent and Tool Evaluation

**Objective:** Measure component performance so VESPER can select
strategies based on evidence.

### Model evaluation

Evaluate:

-   Reasoning quality.
-   Instruction following.
-   Tool-call correctness.
-   Structured-output validity.
-   Coding and debugging.
-   Context handling.
-   Multilingual performance.
-   Latency.
-   Resource consumption.
-   Reliability across repeated trials.

### Agent evaluation

Compare relevant patterns such as:

-   Direct tool-calling agents.
-   ReAct-style agents.
-   CodeAct-style agents.
-   Planning/execution agents.
-   Multi-agent workflows.

### Tool evaluation

Measure:

-   Success rate.
-   Execution latency.
-   Error rate.
-   Reliability.
-   Recovery behavior.
-   Permission behavior.

### Hardware evaluation

Measure workload suitability for local hardware and identify tasks that
benefit from optional cloud inference.

### Deliverables

-   Repeatable evaluation harness.
-   Representative task set.
-   Model/agent/tool scorecards.
-   Resource and latency measurements.
-   Documentation and tests.

**Exit criteria:** Model, agent and tool selection can be informed by
repeatable evaluation data rather than assumptions.

------------------------------------------------------------------------

## IA-05 --- Understanding, Context and Environment Intelligence

**Objective:** Enable VESPER to understand the user's intention and
maintain an accurate view of the relevant computer environment.

### A. Request understanding

Support:

-   Natural and imperfect language.
-   Ambiguous requests and appropriate clarification.
-   Multi-part tasks.
-   Implicit context.
-   Goal and constraint extraction.
-   Task dependency identification.
-   Distinguishing user instructions from untrusted environmental
    content.

### B. System awareness

Discover and represent available information about:

**Hardware** - CPU, GPU, RAM and storage. - Battery and power
information. - Temperature and sensors where available. - Network
adapters and connected devices.

**Operating system** - Windows version and configuration. - Available
services. - Environment variables where authorized. - Installed runtimes
and development tools. - Available system capabilities.

**Processes** - Running processes and process IDs. - Resource
consumption. - Executable paths where accessible. - Process
relationships and associated windows.

**Applications** - Installed applications and identities. - Installation
locations and versions where available. - Running instances. - Open
windows. - Application availability.

### C. Dynamic application discovery

Use multiple discovery sources where appropriate:

-   Start Menu shortcuts.
-   Application User Model IDs (AUMIDs).
-   Installed package information.
-   Registry inventory.
-   Executable and PATH discovery.
-   Supported package-manager inventory.

Detect inventory changes, including newly installed or removed
applications, and refresh the environment model.

No single discovery source should be assumed to provide a complete
inventory.

### D. Context assembly

Gather task-relevant context before acting. For a development request,
for example, this may include the current workspace, project structure,
runtime availability, running servers and relevant errors.

### Deliverables

-   Structured system/environment inventory.
-   Application and process discovery.
-   Inventory refresh/change detection.
-   Context assembly interfaces.
-   Documentation and tests.

**Exit criteria:** VESPER can inspect its environment and identify
relevant applications, processes, resources and context without
application-specific hardcoding.

------------------------------------------------------------------------

## IA-06 --- Universal Tool Infrastructure and Execution Engine

**Objective:** Give VESPER a provider-independent, extensible set of
capabilities and one controlled execution path.

### A. Tool contract

A tool definition should consistently describe:

-   Identity and name.
-   Purpose and description.
-   Input parameter schema.
-   Output/result schema.
-   Required permissions.
-   Risk classification.
-   Availability and version.
-   Capability/domain metadata.
-   Execution handler.

### B. Tool registry

Support:

-   Registration and unregistration.
-   Discovery and lookup.
-   Definition/schema validation.
-   Version and availability tracking.
-   Capability metadata.
-   Dynamic registration.
-   Exposure of authorized tools to agents.
-   Extension/MCP integration where appropriate.

### C. Unified executor

The central executor should:

1.  Receive a tool call.
2.  Resolve the registered capability.
3.  Validate the requested operation and arguments.
4.  Enforce permissions and policy.
5.  Apply timeout, resource and cancellation limits.
6.  Dispatch to the handler.
7.  Capture structured output and errors.
8.  Publish execution events and traces.
9.  Return a normalized result.

All execution paths, including fast paths and fallback paths, must
enforce the same mandatory security policy.

### D. Capability domains

Build or integrate generic capabilities in these domains:

  -----------------------------------------------------------------------
  Domain                              Intended capabilities
  ----------------------------------- -----------------------------------
  System                              Inspect hardware, OS, services and
                                      configuration

  Processes                           Discover, inspect, monitor and
                                      manage processes

  Applications                        Discover, resolve, launch, focus
                                      and manage applications

  Filesystem                          Search, list, read, create, edit,
                                      move and organize authorized files

  Terminal                            PowerShell, command execution and
                                      scripting

  Desktop                             Screenshots, windows, mouse,
                                      keyboard, scrolling and clipboard

  Browser                             Navigation, interaction,
                                      DOM/browser automation and
                                      downloads

  Development                         Workspace operations, code
                                      execution, testing, debugging and
                                      builds

  Network                             Connectivity inspection and
                                      authorized network operations

  Packages                            Discover, install, update and
                                      uninstall software under policy

  Integrations                        MCP servers, APIs and external
                                      services
  -----------------------------------------------------------------------

These are capability domains, not a list of individual applications.
Generic operations should work across applications. Specialized app
integrations are optional extensions.

### E. Provider-independent tool calling

Support:

-   Native function/tool calling.
-   Structured tool-call generation.
-   Normalization of provider-specific tool-call responses.
-   A controlled fallback for models without native tool calling.
-   One central validation and execution path regardless of provider.

### Deliverables

-   Verified tool contract and registry.
-   Central executor and normalized results.
-   Generic capability domains.
-   Model/provider-independent agent interface.
-   Permission enforcement on every execution path.
-   Execution events and traces.
-   Documentation and tests.

**Exit criteria:** Different supported models and agents can discover
and invoke the same registered capabilities through one secure execution
infrastructure.

------------------------------------------------------------------------

## IA-07 --- Universal Computer Interaction and Application Control

**Objective:** Enable VESPER to interact with applications and the
desktop through generic mechanisms, including unfamiliar applications.

### A. Windows UI Automation

Implement where supported:

-   UI tree inspection.
-   Accessible element discovery.
-   Buttons, text fields, menus and dialogs.
-   Element selection and invocation.
-   Window controls.
-   Keyboard interaction.
-   Element state inspection.

### B. Visual computer interaction

Implement:

-   Screenshot capture.
-   Visual screen understanding.
-   Visual element localization.
-   Mouse movement and clicking.
-   Double-clicking and dragging.
-   Keyboard input and shortcuts.
-   Scrolling.
-   Window focusing and management.
-   Clipboard interaction.

### C. Interaction strategy

Select the strongest available interaction method for the target:

1.  Application API when available and appropriate.
2.  Accessibility/UI Automation.
3.  Browser DOM and semantic browser controls.
4.  Visual understanding with mouse/keyboard interaction.

Support fallback when an application does not expose sufficient semantic
UI information.

### D. Browser automation

Support:

-   Browser discovery and session management.
-   Tabs and windows.
-   Navigation.
-   DOM inspection.
-   Semantic locators.
-   Form and page interaction.
-   Downloads.
-   Screenshot-based fallback.
-   Safe handling of authenticated sessions.

### E. Development environment interaction

Support actual development workflows:

-   Workspace and project discovery.
-   File creation and modification.
-   Terminal execution.
-   Runtime and toolchain discovery.
-   Dependency installation under policy.
-   Code execution.
-   Build and test systems.
-   Debugging.
-   Git operations.
-   Result inspection.

### Deliverables

-   Generic Windows desktop interaction.
-   UI Automation adapter.
-   Visual interaction adapter.
-   Browser automation adapter.
-   Development execution adapter.
-   Interaction fallback strategy.
-   Documentation and tests.

**T-03 closure:** The focused Windows desktop/filesystem validation slice is
accepted with documented limitations. Automated and live evidence is recorded
in `docs/testing/T-03_WINDOWS_DESKTOP_FILESYSTEM_VALIDATION.md`. HWND targeting,
central authorization, representative packaged-app workflows, OCR targeting,
and safe action reporting passed. Explorer `SetScrollPercent`, child-control
stale-race reproduction, minimized/offscreen child state, and executable-alias
association remain provider- or launcher-dependent; unverified behavior is
reported as such and does not block acceptance of the validated core.

**Exit criteria:** VESPER can operate supported and unfamiliar
applications using generic computer interaction, and can execute
meaningful development tasks in authorized workspaces.

------------------------------------------------------------------------

## IA-08 --- Agent Orchestration, Planning and Autonomous Execution

**Objective:** Enable VESPER to combine capabilities into reliable
multi-step task completion.

### A. Planner

-   Understand the final goal.
-   Break work into subtasks.
-   Identify dependencies and constraints.
-   Select tools, agents and execution strategies.
-   Identify risks and approval requirements.
-   Create an executable plan.

### B. Executor

-   Run planned actions.
-   Invoke tools through the central executor.
-   Track task state.
-   Collect results.
-   Handle errors and retries.
-   Re-plan when necessary.
-   Report progress.

### C. Verifier

Verify actual outcomes using independent observations where possible.

Examples:

-   Confirm that a file exists and contains expected content.
-   Confirm that a process is running.
-   Confirm that an application opened.
-   Confirm that a project builds.
-   Confirm that tests pass.
-   Confirm that a requested state change actually occurred.

A model response saying "Done" is not proof.

### D. Multi-agent orchestration

Support specialized agents where justified, for example:

-   Research agent.
-   System agent.
-   Coding agent.
-   Browser agent.
-   Filesystem agent.
-   Planning agent.
-   Verification agent.

All agents must share the same tool registry, executor and permission
enforcement. Avoid creating agents that merely duplicate the same
functionality.

### E. Durable and long-running tasks

Implement:

-   Task checkpoints.
-   Persistent execution state.
-   Pause and resume.
-   Cancellation.
-   Retry policies.
-   Failure recovery.
-   Progress updates.
-   Safe concurrency and parallel execution.
-   Human approval interrupts.

### Deliverables

-   Planning and execution loop.
-   Verifier integration.
-   Agent coordination.
-   Durable task state.
-   Recovery and cancellation.
-   Representative end-to-end workflows.
-   Documentation and tests.

**Exit criteria:** VESPER can complete complex multi-step tasks, adapt
to reasonable failures and provide evidence of completion.

**T-04 status:** The bounded single-agent workflow and task-execution scope is
accepted. Registered-tool execution, dependency and conditional recovery,
central authorization, independent step verification, lifecycle reporting and
a real two-step filesystem workflow passed focused validation. See
`docs/roadmap/IA-08_IMPLEMENTATION_PLAN.md` for test evidence. Advanced
multi-agent coordination and distributed/parallel execution remain deferred;
this T-04 acceptance does not claim completion of every broader IA-08 goal.

------------------------------------------------------------------------

## IA-09 --- Experience Learning, Adaptive Intelligence and Proactivity

**Objective:** Use verified execution experience to improve future
decisions and support authorized proactive work.

### A. Execution trace system

Capture useful structured information:

-   User request and task ID.
-   Relevant context references.
-   Model and agent selected.
-   Plan and strategy.
-   Tool selections and validated arguments.
-   Permission decisions.
-   Execution results and errors.
-   Latency and resource information.
-   Recovery attempts.
-   Verification results.
-   Final outcome.
-   User feedback.

Protect secrets and sensitive data; traces must follow privacy and
retention policies.

### B. Adaptive strategy selection

Use measured evidence to improve:

-   Model selection for task categories.
-   Tool selection and ordering.
-   Agent selection.
-   Execution strategy.
-   Recovery strategy.
-   Reliability estimates.

Learning must be measurable and evaluated against baselines. Merely
storing logs is not learning.

### C. Proactive intelligence

Introduce authorized background capabilities such as:

-   System monitoring.
-   Resource anomaly detection.
-   Application health monitoring.
-   Scheduled tasks.
-   Event-triggered workflows.
-   Reminders and notifications.
-   Project monitoring.
-   Background research.
-   Context-aware suggestions.

### D. Safe self-improvement and extension proposals

VESPER may identify and propose:

-   Missing capabilities.
-   New tools.
-   New integrations.
-   New extensions.
-   Better strategies.
-   Improved model configurations.

It must not independently rewrite protected core code, change its own
permission boundaries or bypass approval controls. Extension
installation and updates must follow the Extension Manager's validation
and permission process.

### Deliverables

-   Structured trace capture.
-   Trace analysis and evaluation.
-   Measurable adaptive routing/strategy improvements.
-   Authorized proactive monitoring.
-   Safe extension proposals.
-   Documentation and tests.

**Exit criteria:** VESPER can use verified experience to improve
measurable decisions and perform authorized background monitoring.

------------------------------------------------------------------------

## IA-10 --- Integrations, Remote Access, Security Hardening and Real-World Validation

**Objective:** Make VESPER a secure, extensible personal assistant
across authorized services and devices.

### A. External integrations

Support extensible connections to:

-   MCP servers.
-   Web services and APIs.
-   Email and calendar.
-   Cloud storage.
-   Development platforms.
-   Messaging services.
-   Other authorized applications.

Integrations should be extensions, not reasons to modify the protected
core.

### B. Remote VESPER

Support communication from other authorized devices to the connected
laptop.

Conceptual architecture:

``` text
PHONE / TABLET / AUTHORIZED DEVICE
                |
       AUTHENTICATED CLIENT
                |
       ENCRYPTED CONNECTION
                |
       VESPER REMOTE SERVICE
                |
       INTELLIGENCE / TASK CORE
                |
       AUTHORIZED LOCAL AGENT
                |
          WINDOWS SYSTEM
```

Required capabilities:

-   Device enrollment.
-   Strong authentication.
-   Encrypted communication.
-   Device and session management.
-   Access-control policies.
-   Secure command delivery.
-   Permission checks.
-   Connection and availability monitoring.
-   Recovery from interrupted sessions.

Remote execution requires an available, powered and connected execution
host. A powered-off or unreachable laptop cannot perform local tasks.

### C. Security hardening

Use risk-based, capability-scoped permissions.

  -----------------------------------------------------------------------
  Risk                    Example                 Expected behavior
  ----------------------- ----------------------- -----------------------
  Low                     Inspect system          Automatic within
                          information, list       granted scope
                          authorized files, open  
                          ordinary applications   

  Moderate                Create files, edit      Automatic within
                          authorized projects,    bounded scope
                          run ordinary commands   

  High                    Delete important data,  Just-in-time approval
                          install software,       
                          change sensitive        
                          settings                

  Critical                Transmit sensitive data Explicit confirmation
                          externally, financial   or user handoff
                          or irreversible         
                          actions,                
                          security-boundary       
                          changes                 
  -----------------------------------------------------------------------

Additional requirements:

-   Least privilege.
-   Capability-scoped authorization.
-   Sandboxed code execution where appropriate.
-   Secret and credential protection.
-   Prompt-injection defenses.
-   Untrusted content isolation.
-   Bounded execution.
-   Timeouts and cancellation.
-   Audit logs.
-   Emergency stop.
-   Safe remote access.
-   No permission bypass through alternate execution paths.

### D. Real-world evaluation

Evaluate complete workflows, not just isolated tool calls.

Use representative scenarios across:

-   System diagnostics.
-   Application discovery and control.
-   File operations.
-   Browser workflows.
-   Development and debugging.
-   Multi-application tasks.
-   Long-running tasks.
-   Failure recovery.
-   Permission enforcement.
-   Remote operation.

Use OSWorld and other relevant computer-use benchmarks as research
references, while maintaining a VESPER-specific evaluation suite.

### Deliverables

-   External integration framework.
-   Remote access architecture and client.
-   Security audit and hardened policies.
-   End-to-end evaluation suite.
-   Reliability and failure analysis.
-   Operational documentation.

**Exit criteria:** VESPER can operate across authorized devices and
integrations, enforce its security model and demonstrate reliable
performance on realistic end-to-end tasks.

------------------------------------------------------------------------

# 5. Cross-phase requirements

These requirements apply throughout IA-01 to IA-10. They are not
postponed until the final phase.

## Security

-   Establish security boundaries during architecture work.
-   Enforce authorization centrally from the first executable tool path.
-   Apply the same policy to normal, fast, fallback and background
    execution.
-   Treat screen, document, website and application content as untrusted
    data.
-   Require approval for consequential actions.
-   Keep the protected core and extension permissions isolated.

## Observability and traces

-   Assign task and execution identifiers.
-   Publish meaningful lifecycle events.
-   Record structured execution outcomes.
-   Redact secrets and protect sensitive data.
-   Make failures diagnosable.
-   Build trace capture early; implement adaptive learning later.

## Documentation

Every new or substantially modified feature must have documentation
explaining:

-   Purpose.
-   Architecture.
-   Interfaces and contracts.
-   Implementation.
-   Dependencies.
-   Configuration.
-   Security and permissions.
-   Usage.
-   Tests and limitations.

## Testing and verification

Each phase must include:

-   Unit tests for new logic.
-   Integration tests for component boundaries.
-   Regression tests for existing functionality.
-   Permission and failure-path tests where relevant.
-   Live VESPER verification for user-visible capabilities.
-   Evidence of actual outcomes.
-   Independent review before phase freeze.

------------------------------------------------------------------------

# 6. Phase completion protocol

Do not move to the next phase merely because implementation has started
or a coding agent reports success.

Use this sequence for every phase:

1.  **Research:** Inspect relevant references and existing code.
2.  **Audit:** Confirm the actual current behavior and gaps.
3.  **Design:** Define the smallest architecture change that satisfies
    the phase.
4.  **Implement:** Make focused changes in the existing architecture.
5.  **Test:** Run focused, integration and regression tests.
6.  **Document:** Add or update feature documentation.
7.  **Live verification:** Exercise the capability through VESPER.
8.  **Independent audit:** Inspect diffs, execution paths, security and
    test evidence.
9.  **Freeze:** Record completed scope, limitations and remaining work.

A phase report must distinguish: - Implemented. - Tested. -
Live-verified. - Not implemented. - Known limitations. - Deferred work.

Never claim a test or live behavior succeeded without actual evidence.

------------------------------------------------------------------------

# 7. Phase status tracking

This is the initial planning status, not a claim about repository
completion.

  -----------------------------------------------------------------------
  Phase                   Name                    Initial status
  ----------------------- ----------------------- -----------------------
  IA-01                   Research, Architecture  Audit required
                          Audit and Capability    
                          Mapping                 

  IA-02                   Intelligence Controller Audit required
                          and Orchestration       
                          Foundation              

  IA-03                   Intelligence and Model  Audit required
                          Registry                

  IA-04                   Model, Agent and Tool   Audit required
                          Evaluation              

  IA-05                   Understanding, Context  Audit required
                          and Environment         
                          Intelligence            

  IA-06                   Universal Tool          Current engineering
                          Infrastructure and      focus; verify
                          Execution Engine        repository state

  IA-07                   Universal Computer      Pending audit
                          Interaction and         
                          Application Control     

  IA-08                   Agent Orchestration,    Pending audit
                          Planning and Autonomous 
                          Execution               

  IA-09                   Experience Learning,    Pending audit
                          Adaptive Intelligence   
                          and Proactivity         

  IA-10                   Integrations, Remote    Pending audit
                          Access, Security        
                          Hardening and           
                          Real-World Validation   
  -----------------------------------------------------------------------

Update this table only when repository changes and verification evidence
justify a status change.

------------------------------------------------------------------------

# 8. Definition of the finished VESPER

The long-term target is a system that can:

-   Understand natural requests and relevant context.
-   Know what models, tools, applications and resources are available.
-   Observe the computer's current state.
-   Discover newly installed applications and changing system
    capabilities.
-   Select and combine generic tools without application-specific
    hardcoding for ordinary operations.
-   Operate applications through APIs, accessibility interfaces and
    visual interaction.
-   Work with files, processes, terminals, browsers and development
    environments.
-   Research, code, build, test and debug.
-   Plan and execute complex tasks across multiple applications.
-   Verify real outcomes and recover from failures.
-   Use experience to improve its decisions.
-   Perform authorized proactive monitoring and automation.
-   Connect to external services and authorized remote devices.
-   Protect the user's data, system and authority through enforceable
    security boundaries.
-   Continue working locally where practical, with optional cloud
    intelligence.

**The governing principle: VESPER should not need to know every possible
action in advance. It should understand its environment, discover the
capabilities available to it, reason about which capabilities can
accomplish a goal, and safely combine them to achieve that goal.**

------------------------------------------------------------------------

# 9. Research references

These references inform the roadmap. They are architectural and
technical references, not a requirement to copy their complete
implementations.

### OpenJarvis

-   Architecture overview:
    https://open-jarvis.github.io/OpenJarvis/architecture/overview/
-   Tool guide:
    https://open-jarvis.github.io/OpenJarvis/user-guide/tools/
-   Source repository: https://github.com/open-jarvis/OpenJarvis

### Agent orchestration and coding

-   OpenHands: https://github.com/All-Hands-AI/OpenHands
-   LangGraph: https://docs.langchain.com/oss/python/langgraph/overview

### Tool and integration standards

-   Model Context Protocol: https://modelcontextprotocol.io/
-   MCP specification: https://modelcontextprotocol.io/specification/

### Windows and computer interaction

-   Windows UI Automation overview:
    https://learn.microsoft.com/en-us/windows/win32/winauto/uiauto-uiautomationoverview
-   Application User Model IDs:
    https://learn.microsoft.com/en-us/windows/configuration/find-the-application-user-model-id-of-an-installed-app
-   Playwright: https://playwright.dev/docs/intro
-   OpenAI computer-use guide:
    https://developers.openai.com/api/docs/guides/tools-computer-use/

### Evaluation

-   OSWorld project: https://os-world.github.io/
-   OSWorld research paper: https://arxiv.org/abs/2404.07972

### Remote access

-   Tailscale access controls: https://tailscale.com/kb/1018/acls/

------------------------------------------------------------------------

**Roadmap rule:** This document is the master scope reference.
Individual phase implementation plans may add technical detail,
acceptance tests and task breakdowns, but must not silently remove or
redefine these goals. Any change to phase scope must be explicitly
reviewed and recorded here.

## T-06 stabilization checkpoint

**Status: NOT ACCEPTED; partial live baseline recorded.** Earlier
capability-focused tests passed 230 tests. The latest focused T-06 regression
batch passed **23 tests** after updating stale STT test fixtures to the current
IndicTranscribe result/config contract. Python 3.13.2 and pytest 9.2.0 run
successfully when invoked with access to the existing interpreter; the earlier
“Access is denied” was the restricted execution boundary, not a broken venv.

Live browser results are split by integration. A connected Chrome page
successfully searched YouTube for “python tutorial,” exposed video results,
scrolled, and opened a result. Earlier isolated CDP checks through VESPER's
adapter passed Example.com and an httpbin form workflow. In the latest isolated
adapter run, YouTube navigation returned but extraction timed out and semantic
result click failed. Extending the wait did not fix it and was reverted. The
normal app has no configured loopback CDP endpoint; app-level YouTube workflow
and scrolling/tab operations through VESPER remain unverified (no browser
scroll tool is registered).

A normal app startup loaded memory embeddings, Piper voices, AEC/loopback,
IndicTranscribe OpenVINO on CPU, microphone, tray and UI bridge. In a human
microphone trial, “Open Notepad” was transcribed accurately twice. Both
orchestration tasks failed because Planner rejected the returned plan as
invalid (`ValueError`); Notepad was not launched. The planner currently logs
only the exception type, so the exact contract violation was not captured.
This is a confirmed voice-to-action blocker, separate from STT. Hindi, mixed
language and the other requested spoken commands were not tested live. The
production model is IndicTranscribe, not Whisper; default language is Hindi
mixed mode. No speculative STT change was made.

The user-spoken wake event in this run was expected; it does not validate the
previously observed startup false wake. The false-wake cause remains
unconfirmed and unchanged. Startup succeeded; this run required force-stopping
only the exact app PID after Ctrl+C and window-close attempts failed, so this
run does not prove graceful shutdown. A prior run recorded clean audio/TTS/tray
shutdown, but process/resource cleanup was not rechecked here. Live single-run
latencies: STT 0.35–0.43 s, memory retrieval 0.24–0.53 s, planner response
about 11–15 s; TTS reported first audio 11.5–24.9 s and total 13.8–27.3 s.
The TTS timer begins before streamed text is available, so those figures
include upstream queue/model wait and are not isolated synthesis timings. No
sustained CPU/RAM/GPU profiling was done. These limits and the live planner
failure keep T-06 **not accepted**; this is a provisional baseline only.