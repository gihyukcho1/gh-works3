---
name: codebase-design
description: Design or improve module interfaces and seams. Use when deciding where behavior belongs, reducing caller knowledge, or testing a module through its public interface.
---

# Codebase Design

This Codex adaptation uses Matt Pocock's codebase-design vocabulary.

- A **module** groups a behavior and has an **interface** and an **implementation**. The interface includes everything callers must know, such as units, ordering, configuration, errors, and invariants. The implementation owns the details.
- **Depth** measures how much behavior callers and tests can use through a small interface. **Leverage** is what callers gain from that depth. **Locality** is the ability to change or verify a rule in one place.
- A **seam** is where behavior can vary through an interface. An **adapter** implements that interface for one environment or dependency.

Trace all applicable callers before moving a rule. Put the behavior in the existing owning module when possible. If removing a proposed module would simply eliminate forwarding code, skip it. If removal would spread the same rule among callers, the module earns its place.

Keep pure calculations in the domain. Test them through the same interface as production callers. Use a local stand-in for a dependency when it gives a faithful test without changing the public interface. Put remote and external effects behind a narrow seam when production and local tests need different adapters. Keep private test seams private.

When several designs fit, compare what each makes callers know, where a future change would land, and how the normal entry point can be tested. Preserve observable coverage when consolidating tests around that entry point.
