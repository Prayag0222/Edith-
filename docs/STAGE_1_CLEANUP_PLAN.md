# STAGE 1: Cleanup and Consolidation Plan

## Repository Audit Findings
The repository contains 7 phases of development documentation and several temporary artifacts. Many phase-specific implementation plans and reports are now redundant.

## Files to Preserve
- `app/` (Active source code)
- `docs/VESPER_ARCHITECTURE.md` (To be created)
- `README.md`
- Core configuration and database files.

## Files to Consolidate
- Consolidate all Phase 1-7 documentation into `docs/VESPER_ARCHITECTURE.md`.

## Files Identified as Redundant
- Phase-specific `PHASE_X_IMPLEMENTATION_PLAN.md` (all 7).
- Individual phase reports (e.g., `PHASE_4_FINAL_REPORT.md`).
- Temporary scripts (e.g., `clean_memory.py`, `reindex_memory.py`).

## Cleanup Actions
- **SAFE**: Move all obsolete `PHASE_*.md` files to `docs/archive/`.
- **SAFE**: Consolidate information into `docs/VESPER_ARCHITECTURE.md`.
- **SAFE**: Remove identified temporary scripts.
- **REVIEW_REQUIRED**: Verify `app/voice_v2/requirements.txt` vs top-level `requirements.txt`.

## Directory Organization
- `docs/` will contain `VESPER_ARCHITECTURE.md`, `README.md`, and `archive/`.

## Testing Strategy
- Run existing regression test suites to ensure no functionality is lost due to file removal or consolidation.
