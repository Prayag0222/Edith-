# VESPER Intelligence Architecture GAP Report

## Executive Summary
This document serves as the permanent development backlog for the transition of VESPER from a voice assistant to an intelligent, autonomous agentic system. It maps the architectural gap between our current state and the reference OpenJarvis architecture.

---

## Architecture Gap Table

| Capability | Current VESPER Implementation | Relevant Source | OpenJarvis Reference | Limitation | Priority | Implementation Phase | Dependencies |
|---|---|---|---|---|---|---|---|
| **Intelligence/Model Discovery** | Static inventory in `ModelManager` | `app/llm/model_manager.py` | `src/openjarvis/intelligence/model_catalog.py` | Lacks automated capability verification | Medium | IA-02 | CoreConfig |
| **Model Evaluation & Routing** | Manual selection (online-first/ollama) | `app/llm/client.py`, `app/llm/provider_manager.py` | `src/openjarvis/intelligence/routing.py` | Lacks capability-based routing | High | IA-03 | Model Discovery |
| **Intelligence Orchestrator** | Monolithic `OrchestratorAgent` | `app/tools/orchestrator.py` | `src/openjarvis/core/orchestrator.py` | Hard-coded logic | High | IA-02 | Model Registry |
| **Task Understanding & NLU** | Implicit in LLM prompt | `app/llm/client.py` | `src/openjarvis/core/prompt/` | Lacks intent/entity classification | High | IA-01 | N/A |
| **Agent Architecture** | Monolithic ToolUse | `app/tools/orchestrator.py` | `src/openjarvis/agents/` | No abstraction | High | IA-03 | Orchestrator |
| **Tool Execution** | Standardized (Unified Contracts) | `app/tools/contracts.py`, `app/tools/base.py` | `src/openjarvis/tools/` | Requires sandbox/isolation | High | IA-02 | N/A |
| **Planner–Executor–Verifier** | Reactive | `app/tools/orchestrator.py` | Implementation in `agents/` | Missing planning loop | Critical | IA-04 | Unified Execution |
| **Event Bus & Proactivity** | None | N/A | `src/openjarvis/core/events.py` | Missing functionality | High | IA-05 | Architecture hardening |
| **Learning/Trace-driven** | Passive logging | `app/experience/` | `src/openjarvis/learning/` | Missing mining/training loop | Medium | IA-08 | Trace Collection |
| **Memory** | Structured/Vector DB | `app/memory/` | `src/openjarvis/memory/` | Needs semantic consolidation | Medium | IA-06 | N/A |
| **Voice/Full-Duplex** | Half-duplex | `app/voice_v2/` | `src/openjarvis/speech/` | Blocks barge-in/low latency | Critical | IA-01 | Core Redesign |
| **Security/Isolation** | Tool-based authorization | `app/tools/permissions.py` | `src/openjarvis/security/` | Needs enhanced execution sandbox | Medium | IA-07 | Unified Execution |

---

## Implementation Roadmap (10 Phases)
*IA-01:* Infrastructure and Foundation (Audio, Event Bus, Modular NLU)
*IA-02:* Unified Tool Execution Engine and Intelligent Orchestrator
*IA-03:* Model Registry and Intelligent Routing
*IA-04:* Planner–Executor–Verifier Architecture
*IA-05:* Event Bus and Proactive Trigger System
*IA-06:* Episodic/Semantic Memory Consolidation
*IA-07:* Execution Isolation and Security Hardening
*IA-08:* Experience-driven Learning Loop (Trace Mining)
*IA-09:* Multimodal Context Integration (Vision)
*IA-10:* Optimization and Hardening (Observability, Containerization)
