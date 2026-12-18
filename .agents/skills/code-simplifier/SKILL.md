---
name: code-simplifier
description: Simplify recently changed code when a focused cleanup can improve clarity and maintenance while preserving behavior. Use within the current coding scope or on a range the user selects.
---

# Code Simplifier

This skill adapts the Claude Code PR Review Toolkit's code-simplifier agent for Codex and RaptorLift.

1. Read the applicable `AGENTS.md` files. Inspect the changed code, its callers, and the checks that cover its public behavior.
2. Look for avoidable nesting, duplicate decisions, unclear names, and wrappers with no responsibility. Apply a small edit when it makes the logic easier to follow. Use explicit control flow where a dense expression would hide cases or ordering.
3. Preserve outputs, error behavior, interfaces, side effects, ordering, and the limits the original change is meant to satisfy. Keep abstractions that isolate a real concern. Leave independent worktree changes outside the pass.
4. Recheck the diff, then run the affected checks through the normal entry point. Report significant edits and any verification gap. If no edit improves clarity with the same behavior, leave the code as it is.
