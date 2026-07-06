# HCC Memory and HiL Architecture

This document describes the new Human-in-the-Loop (HiL) guardrail and three-layer HCC memory added to the dbt self-healing pipeline.

The goal is to move from one-off LLM repairs toward an auditable repair system that can accumulate reusable repair knowledge while keeping risky semantic changes under human control.

## Overview

The active repair flow is:

```text
dbt failure
-> collect raw evidence
-> build parsed diagnosis and repair unit
-> retrieve learned HCC wisdom
-> ask LLM for a bounded patch
-> apply patch in isolated workspace
-> validate with dbt
-> run repair guard and data-diff checks
-> write HiL report if risk is not low
-> update HCC memory from the completed run
```

No patch is applied to the source repository directly. Patches are still applied only inside:

```text
experiments/workspaces/<run_id>/
```

Run artifacts are still written to:

```text
experiments/runs/<run_id>/
```

## HCC Memory

HCC memory has three layers.

### Layer 1: Raw Evidence

Layer 1 is an index of raw run artifacts. It does not rewrite or summarize the evidence; it points to the files produced by each run.

Stored at:

```text
experiments/memory/raw_index.jsonl
```

Typical indexed artifacts:

```text
failure_context.json
diagnosis.json
selected_repair_unit.json
llm_response.json
applied_patch.diff
validation_result.json
benchmark_result.json
repair_guard_report.json
human_approval.json
```

Purpose:

```text
audit
replay
debug
traceability
```

### Layer 2: Parsed Case Memory

Layer 2 converts raw artifacts into structured case summaries.

Stored at:

```text
experiments/memory/parsed_cases.jsonl
```

Each parsed case records:

```text
case_id
scenario_id or batch_id
fault_class
failure message
selected repair files
read-only context files
changed files
changed patch patterns
validation outcome
benchmark outcome
risk level
human decision
failure reasons
```

Purpose:

```text
statistics
similar-case retrieval
repair-unit diagnosis
HiL risk analysis
```

### Layer 3: Learned Repair Wisdom

Layer 3 stores reusable repair knowledge extracted from successful, approved, failed, or rejected runs.

Stored at:

```text
experiments/memory/learned_knowledge.jsonl
```

Wisdom is not a copied patch. It is a reusable lesson:

```text
symptoms
root-cause pattern
recommended strategy
forbidden strategy
preferred repair surface
validation recipe
risk policy
supporting cases
confidence
```

Positive wisdom is learned from:

```text
benchmark_success = true
or human_decision = approved
```

Negative wisdom is learned from:

```text
validation failure
high-risk guard result
or human_decision = rejected
```

Example positive wisdom:

```text
For join-grain failures, identify the intended grain and pre-aggregate child tables before joining.
Do not use SELECT DISTINCT as a blanket fanout fix.
Validate row count, unique key count, and metric deltas.
```

Example negative wisdom:

```text
Editing seed/raw CSV files can make validation pass while violating repair policy.
Prefer ingestion parser, staging compatibility, seed config, or quarantine logic.
```

## Wisdom Retrieval

Before the LLM prompt is built, the pipeline retrieves relevant wisdom using:

```text
fault_class
scenario_id
failure message
selected repair files
```

Retrieved wisdom is added to `failure_context.json`:

```json
"retrieved_repair_knowledge": [
  {
    "knowledge_id": "...",
    "kind": "positive | negative",
    "fault_class": "...",
    "recommended_strategy": [],
    "forbidden_strategy": [],
    "preferred_repair_surface": [],
    "validation_recipe": [],
    "risk_policy": {},
    "confidence": 0.75,
    "evidence_case_count": 3
  }
]
```

The LLM prompt treats this as guidance, not as ground truth. Current failure evidence still wins if it conflicts with prior wisdom.

## HiL Guardrail

HiL is the approval layer for risky repairs. It is based on risk signals, not only fixed error labels.

Risk signals include:

```text
failure class
files touched
patch patterns
data-diff warnings
source-data edits
test weakening
downstream/semantic risk
missing evidence
```

The guard writes:

```text
experiments/runs/<run_id>/repair_guard_report.json
experiments/runs/<run_id>/repair_guard_report.md
```

The JSON report includes:

```text
risk_level
risk_reasons
auto_apply_allowed
requires_human_review
files_touched
repair_target
root_cause
data_diff
```

By default the guard is report-only.

To enforce the guard:

```powershell
$env:REPAIR_GUARD_ENFORCE="1"
```

When enforcement is enabled, a medium/high-risk repair is not treated as an automatic success.

## Review Queue

List pending human reviews:

```powershell
.\experiments\scripts\list_pending_reviews.ps1
```

Approve or reject a run:

```powershell
.\experiments\scripts\approve_repair.ps1 -RunId <run_id> -Decision approved -Notes "Reviewed data diff"
.\experiments\scripts\approve_repair.ps1 -RunId <run_id> -Decision rejected -Notes "Wrong root cause"
```

Approval is written to:

```text
experiments/runs/<run_id>/human_approval.json
```

The approval artifact is later included in benchmark evaluation and HCC memory extraction.

## Backfilling Memory

Build or rebuild HCC memory from existing runs:

```powershell
.\experiments\scripts\update_hcc_memory.ps1
```

Only a specific run:

```powershell
.\experiments\scripts\update_hcc_memory.ps1 -RunId <run_id>
```

Most recent N runs:

```powershell
.\experiments\scripts\update_hcc_memory.ps1 -Limit 50
```

## Practical Policy

Low-risk repairs may be candidates for auto-apply:

```text
SQL syntax typo
YAML syntax or indentation
clear dbt config typo
DuckDB compatibility fix
```

Medium/high-risk repairs should go through HiL:

```text
join logic
aggregation grain
metric logic
deduplication
filter changes
snapshot keys
source or seed data edits
test weakening
unknown root cause
```

The repair system should prefer:

```text
bounded repair
evidence-based diagnosis
data-diff checks
human approval for semantic changes
learning from approved or rejected outcomes
```
