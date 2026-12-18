---
name: code-review
description: Plan the checks before implementing a RaptorLift change or review a local diff for actionable defects in behavior, security, and verification.
---

# Code Review

## Before implementation

Read the applicable project instructions and trace the change through the normal caller, the owning module, and the tests. Identify the expected behavior, the smallest scope that covers it, and the checks that will show it works. Ask the contributor to resolve behavior choices when the evidence leaves more than one valid result.

- For robot, planning, and policy changes, check units, coordinate frames, load state, direction, commissioned limits, and the shared simulation and robot path. Identify behavior that needs a physical test.
- For runtime and persistence changes, check state transitions, partial failures, retries, concurrent calls, and older data. Keep side effects in the owning adapter.
- For API and UI changes, check validation at trust boundaries, permission checks, existing callers, and wire compatibility. For MES v2, use the repository's contract checks.
- For changes that handle untrusted data, check bounds and conversions before using sizes or indexes. Verify that invalid input fails safely and that credentials and private data stay out of output.
- Select checks from the [test guide](../../../tests/README.md) and the instructions for the changed area. Verify behavior through the entry point that callers use.

## Review a diff

Read the full requested diff and enough surrounding code to follow the affected behavior. Report only actionable defects tied to a concrete caller or input and to a line in the change. Give the impact and the condition that triggers it. Distinguish checks you ran from checks that still need to run. Return the findings to the contributor in the conversation.

## Upstream llama.cpp

Read the instructions in the upstream checkout. Review the general scope, security, and test checks, then use the checks for the changed area, such as model and GGUF loading, ggml backends, the public API, or server and UI behavior. Verify dependency names in that checkout. Its Jinja engine is in `common/jinja`. Keep review notes private for the contributor.
