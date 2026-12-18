---
name: karpathy-guidelines
description: Apply four coding principles when implementing or refactoring code. Surface assumptions, choose a simple design, limit the diff, and verify the result.
---

# Karpathy Guidelines

This Codex adaptation draws on Andrej Karpathy's observations as collected by the andrej-karpathy-skills project.

1. Before writing code, trace the real caller and state assumptions that affect behavior. If plausible interpretations lead to different results, show the evidence and resolve the choice before implementing it.
2. Use the simplest implementation that meets the request. Reuse an existing owner and avoid speculative options, new layers, and handling for states that cannot occur.
3. Keep the diff limited to the task and match the surrounding style. Remove unused code introduced by the current edit. Leave unrelated cleanup out of the diff.
4. Define observable success. For a fix, confirm the failure case and check that it now passes. For a refactor, check the same caller-visible behavior before and after. Use the repository's test guidance to choose the checks.
