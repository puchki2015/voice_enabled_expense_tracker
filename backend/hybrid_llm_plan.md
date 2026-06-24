# Hybrid Parser + LLM Plan

## Goal
Add LLM-assisted transcript understanding without giving up the deterministic,
testable behavior that makes the current backend safe for expense operations.

The guiding principle is:
- deterministic logic remains the default path
- the LLM is only a helper for ambiguous or low-confidence cases
- no database write happens until the output is validated and confirmed

## Why Hybrid Instead of LLM-Only
The current parser is simple, predictable, and easy to test. That matters because
the application is handling user money and potentially destructive actions like
update and delete.

An LLM can improve flexibility, but it introduces:
- nondeterministic output
- extra latency
- API cost
- possible hallucination or misclassification

A hybrid design gets the best balance:
- fast and cheap for obvious commands
- smarter handling for messy spoken input
- a safer write path for confirmed actions

## Target Architecture

### 1. Transcript Intake
The app receives a raw transcript from the voice provider or frontend.

### 2. Deterministic Parse First
Run the transcript through the current rule-based parser.

If the parser is confident enough:
- keep the existing result
- ask for confirmation on mutating commands
- proceed exactly as today

### 3. LLM Fallback for Ambiguous Cases
If the rule-based parser returns `unknown` or a low-confidence result:
- send the transcript to an LLM
- request strict structured output
- validate the response against a schema

### 4. Validation Gate
Even if the LLM returns a useful result:
- validate types and required fields
- verify amount/date/intent constraints
- reject unsupported or unsafe actions

### 5. Human Confirmation Gate
For add, update, and delete:
- do not write immediately
- show or speak back the parsed command
- require an explicit yes/no confirmation

### 6. Database Mutation
Only after confirmation:
- create, update, or delete the expense row
- store the parsed payload and call metadata

## Proposed Decision Flow

```text
Transcript
   |
   v
Rule-Based Parser
   |
   +--> confident enough? ---- yes --> confirm if write action --> save
   |
   no
   v
LLM Parser
   |
   v
Schema Validation
   |
   +--> valid? ---- no --> ask user to clarify
   |
   yes
   v
Confirmation Required?
   |
   +--> yes --> ask user to confirm
   |
   no
   v
Save / Return Read-Only Result
```

## LLM Responsibilities
The LLM should only do interpretation, not execution.

Good LLM tasks:
- identify intent
- extract amount
- extract category
- infer date references
- detect target expense references
- explain uncertainty in natural language

Bad LLM tasks:
- directly writing to the database
- choosing a different target expense than requested
- silently filling missing critical fields
- skipping confirmation for destructive operations

## Schema for LLM Output
The LLM should return a strict JSON object with fields similar to the current
`ParsedCommand` structure.

Suggested fields:
- intent
- amount
- category
- expense_date
- target_expense_id
- description
- scope
- confidence
- needs_confirmation
- clarification_message

## Confidence Strategy
Use confidence in two layers:

### Parser Confidence
Derived from the deterministic parser.

### LLM Confidence
Derived from the LLM response and post-validation checks.

Recommended policy:
- high confidence: proceed to confirmation for writes, or return read-only data
- medium confidence: ask a confirmation or clarification question
- low confidence: ask the user to restate the command

## Prompt Strategy
The prompt should be short, explicit, and constrained.

Requirements:
- instruct the model to output JSON only
- define the supported intents clearly
- include examples of valid commands
- explain that unsupported or ambiguous commands must be marked uncertain
- forbid inventing values

## Service Layer Changes
The service layer should become orchestration-focused:
- run deterministic parse first
- call the LLM only when needed
- normalize and validate model output
- store the parsed result in call state
- keep confirmation and execution logic separate

## Suggested File-Level Refactor Plan

### `app/voice/parser.py`
- keep the current rule-based parser
- add a small wrapper that decides whether to use the fallback LLM
- preserve the current `ParsedCommand` contract

### `app/voice/services.py`
- add a parser orchestration method
- separate `parse`, `confirm`, and `execute`
- keep database mutations behind a confirmation gate

### `app/api/voice_expenses.py`
- continue to keep routes thin
- route transcript requests through the service layer only

### `app/config/settings.py`
- add configuration values for LLM provider/model selection
- add timeout and fallback toggle settings

## Safety Rules
For this application, safety matters more than convenience.

Mandatory rules:
- never let the model commit writes directly
- never skip confirmation for add/update/delete
- never trust unvalidated JSON
- never allow the model to invent a target expense ID
- always keep an audit trail of parsed intent and source

## Update/Delete Plan
These flows stay confirmation-gated even when the caller tries to wrap up the call.

### Update
- Parse the transcript and identify the target expense plus replacement fields
- Store the parsed command as pending
- Require an explicit `yes` before mutation
- If the caller says an end phrase while update is pending, do not auto-apply it
- Instead, remind the caller that the update still needs confirmation

### Delete
- Parse the transcript and identify the target expense or last-expense scope
- Store the parsed command as pending
- Require an explicit `yes` before mutation
- If the caller says an end phrase while delete is pending, do not auto-apply it
- Instead, keep the call in confirmation mode until the delete is approved or cancelled

### Add
- Add is the only mutating action that may auto-save on an end phrase
- If a pending add exists and the caller says `that's all` or similar, save it automatically and end the call

## Testing Plan
Before shipping the hybrid version, test these cases:

- clear add command handled by rule parser
- messy spoken add command handled by LLM fallback
- update command with missing target ID triggers clarification
- delete command requires confirmation before mutation
- summary and list remain read-only
- invalid LLM JSON is rejected safely
- low-confidence output does not reach the database

## Rollout Plan

### Phase 1: Keep Current Behavior
Ship the current deterministic parser as the default.

### Phase 2: Add LLM Fallback
Enable the LLM only for uncertain or unknown transcripts.

### Phase 3: Tune Thresholds
Review real transcripts and adjust when to fall back.

### Phase 4: Monitor Accuracy
Track:
- parser confidence
- LLM fallback rate
- confirmation rate
- clarification rate
- false positives on intent extraction

## Success Criteria
The hybrid design is successful if:
- common commands still work reliably
- ambiguous speech is handled better than today
- destructive actions still require explicit confirmation
- the system remains testable and cheap enough for normal use

## Final Recommendation
Use the LLM as a fallback interpreter, not as the system of record.

That keeps the backend clean, safer, and easier to reason about while still
improving flexibility for real spoken language.
