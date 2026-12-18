---
name: antislop-code
description: Write or review code comments for RaptorLift. Preserve facts readers need and remove comments that only repeat the code.
---

# Antislop Code

This Codex adaptation uses the comment checks from the Anti Slop project. Apply the purpose check from the local [Antislop skill](../antislop/SKILL.md) to comments in the current change.

- Keep comments that record a reason, invariant, unit, hardware or protocol constraint, concurrency rule, workaround, or license obligation.
- Remove decorative headings, step narration, and comments that restate the signature or the next operation. Keep a TODO only when it identifies a concrete task.
- Use short English sentences and ASCII. Put each sentence on one source line and keep only the details the reader needs.
- During a comment-only pass, preserve executable code and behavior.
