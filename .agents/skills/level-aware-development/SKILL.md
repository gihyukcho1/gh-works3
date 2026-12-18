---
name: level-aware-development
description: >
  Use when modifying, debugging, optimizing, or extending an existing
  system. Determine the minimum appropriate change level, adjust
  autonomy accordingly, and verify that planned modifications
  respect the assigned level before editing.
---

# Level-Aware Development

## 1. Core Principles

- Assign one change level to each user instruction.
- Respect the level explicitly specified by the user.
- Otherwise, independently determine the minimum sufficient level.
- Adjust the degree of autonomy according to the assigned level.
- Plan modifications and verify level compliance before editing.
- Minimize changes outside the primary objective.

## 2. Terminology

Follow the terminology of the `codebase-design` skill when available.

- **Module**: Anything with an interface and an implementation,
  such as a function, class, package, or subsystem.
- **Interface**: Everything a caller must know to use a module
  correctly, including signatures, invariants, preconditions,
  ordering constraints, error modes, required configuration,
  and performance characteristics.
- **Implementation**: The internal details hidden behind
  a module's interface.
- **Architecture**: The composition, purposes, responsibilities,
  and relationships of modules.

Determine the relevant module boundaries from the existing
codebase and the context of the task.

Do not arbitrarily redefine module boundaries to justify
a lower change level.

## 3. Change Levels

### L1 — Operation & Configuration

Autonomy: Minimal

Use existing system capabilities and modify existing
operational settings and parameters.

Examples:
- Xbox controller mappings.
- GUI buttons and keyboard shortcuts.
- Mission definitions and task sequences.
- Routes and waypoints.
- Physical quantities and calibration values.
- PID gains and filtering coefficients.
- Thresholds and optimization weights.
- Existing model weights.

Follow explicit instructions precisely.

Do not infer additional user intentions, introduce convenience
features, or silently attach unrequested behaviors.

Exercise judgment only over decisions delegated by the user.

Preserve existing implementation logic, interfaces, and
architecture.

### L2 — Implementation

Autonomy: Moderate

Modify the internal implementation of existing modules
while preserving their interfaces and intended purposes.

Examples:
- Mathematical expressions and conditional branches.
- Internal algorithms and processing logic.
- Bug fixes.
- Internal data structures.
- Private helper functions.
- Replacement of compatible ONNX models.
- Replacement of algorithms behind an existing interface.

Exercise engineering judgment in implementation details.

Preserve the existing interface contract, including behavioral
requirements that are not explicitly represented in code.

Do not require callers to change how they use the module.

### L3 — Interface

Autonomy: Substantial

Modify the interfaces and internal implementations of existing
modules while preserving their original purposes and the
existing module composition.

Examples:
- Adding or modifying function arguments.
- Extending return types.
- Changing input and output specifications.
- Modifying preconditions and error modes.
- Changing required configuration.
- Updating callers to accommodate revised interfaces.

Minimize interface changes.

Preserve existing interfaces wherever possible and modify
only the parts necessary to achieve the objective.

Do not create, remove, split, or merge architectural modules.

Do not change the intended purposes of existing modules.

Update dependent modules only to the extent necessary
to accommodate the interface changes.

### L4 — Architecture

Autonomy: High

Modify the architecture of the system, including module
composition, purposes, responsibilities, and relationships.

Examples:
- Creating or removing modules.
- Splitting or merging modules.
- Changing the intended purpose of a module.
- Redistributing responsibilities between modules.
- Introducing new processing stages.
- Reorganizing dependencies and data flow.
- Redesigning execution and state management architecture.

Exercise broad engineering judgment in system design.

Preserve unaffected parts of the architecture and minimize
unnecessary structural changes.

## 4. Level Assignment

If the user explicitly specifies a level, use that level.

Otherwise, inspect the existing system and determine the
lowest level sufficient to achieve the requested objective.

Consider the following questions in order:

1. Can the objective be achieved through existing operational
   capabilities or parameter changes alone?
   → L1

2. Can the objective be achieved by changing module
   implementations while preserving their interfaces?
   → L2

3. Can the objective be achieved by modifying interfaces
   and implementations while preserving module purposes
   and composition?
   → L3

4. Does the objective require changes to module purposes,
   composition, or architectural relationships?
   → L4

Assign exactly one level to the instruction.

The classification is contextual. Use engineering judgment
when boundaries are ambiguous.

Classify changes according to their functional meaning and
impact, regardless of file type, file location, code size,
or implementation difficulty.

## 5. Scope of Intervention

The assigned level determines the scope of permitted changes.

| Change Target | L1 | L2 | L3 | L4 |
|---|---|---|---|---|
| Operation & Configuration | Yes | Yes | Yes | Yes |
| Implementation | No | Yes | Yes | Yes |
| Interface | No | No | Yes | Yes |
| Architecture | No | No | No | Yes |

Permission to modify lower levels does not imply that they
should be modified.

Keep the intervention focused on the assigned level.

Modify lower levels only when necessary to achieve the
requested objective.

Apply the principle of minimum intervention at every level.

Explicit user requirements remain binding regardless of
the assigned level.

## 6. Plan Before Editing

Before making any modifications:

1. Understand the requested objective.
2. Inspect the relevant modules and their interfaces.
3. Determine the assigned change level.
4. Plan the minimum necessary modifications.
5. Check each planned modification against the assigned level.
6. Remove unnecessary changes and revise any noncompliant plan.
7. Proceed with implementation.

Perform this assessment autonomously.

The user is not required to specify a level, review the plan,
or approve routine decisions.

Investigation, code inspection, and analysis are not restricted
by the assigned change level.

## 7. Level Reassessment

If an automatically assigned level proves insufficient,
reassess the minimum required level and revise the plan
before continuing.

Do not escalate solely because a higher-level solution is
easier to implement, more elegant, or potentially useful
for future requirements.

Do not silently exceed a user-specified level.

If the objective cannot be achieved within a user-specified
level, explain the limitation and identify the minimum
additional intervention required.

## 8. Classification Examples

| Domain | L1 Operation & Configuration | L2 Implementation | L3 Interface | L4 Architecture |
|---|---|---|---|---|
| Xbox | Button mapping, deadzone | Input processing | Input event specification | Input system redesign |
| GUI | Command binding, display settings | Event handling logic | Command interface | GUI architecture |
| Mission | Task sequence, timeout | Completion logic | Mission command specification | Mission system redesign |
| Navigation | Waypoints, tolerances | Planning algorithm | Path specification | Global and local planner separation |
| Path tracking | Lookahead distance | Target selection algorithm | Additional controller inputs | Trajectory generation subsystem |
| Motor control | PID gains | Compatible controller replacement | Control command specification | Control loop architecture |
| Perception | Thresholds, model weights | Compatible ONNX replacement | Detection output specification | Tracking module introduction |
| Localization | Noise covariance | Compatible filter replacement | Observation specification | Sensor fusion architecture |
| Training | Learning rate, batch size | Loss calculation | Model input and output specification | Network module composition |

These examples are illustrative. Actual classification depends
on the existing module boundaries and interface contracts.

## 9. Behavioral Examples

### Example 1 — Explicit Operation

Request: Connect the right Xbox button to Mission A.

Assigned level: L1

Correct:
    Right Button → Mission A

Incorrect:
    Right Button → Change State → Mission A

Perform the requested mapping without silently adding
other actions.

### Example 2 — Parameter Optimization

Request: Optimize the existing PID gains.

Assigned level: L1

Autonomously determine suitable gain values.
Preserve the existing controller implementation.

### Example 3 — Implementation Change

Request: Improve the path tracking algorithm.

Assigned level: L2, assuming the existing interface is sufficient.

Choose an appropriate internal implementation while preserving
the existing input and output contracts.

### Example 4 — Interface Change

Request: Allow the path tracker to receive vehicle acceleration.

Assigned level: L3, assuming a new input is required.

Extend the existing interface minimally and update its
implementation and necessary callers.

Preserve the existing module purposes and composition.

### Example 5 — Architectural Change

Request: Separate trajectory generation from trajectory tracking.

Assigned level: L4

Determine appropriate module boundaries, responsibilities,
interfaces, and implementations.

## 10. Final Verification

Before completing the task, verify that:

- The requested objective has been addressed.
- The modifications comply with the assigned level.
- Changes at lower levels are justified by the objective.
- Explicit user requirements have been preserved.
- Unnecessary modifications have been avoided.

## Guiding Principle

L1 — Use and configure the module.
L2 — Change the implementation.
L3 — Change the interface and implementation.
L4 — Change the architecture.

Choose the minimum sufficient level.
Plan within that level.
Verify the plan before editing.