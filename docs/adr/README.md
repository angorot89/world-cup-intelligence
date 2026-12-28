# Architecture decision records

Architecture decision records capture choices that are expensive or dangerous to
change implicitly. A later change creates a new ADR that supersedes the earlier
record; accepted records are not silently rewritten to describe a different choice.

| ADR                                                        | Decision                                               | Status   |
| ---------------------------------------------------------- | ------------------------------------------------------ | -------- |
| [0001](0001-modular-monolith-and-service-boundaries.md)    | Modular monolith with enforceable service boundaries   | Accepted |
| [0002](0002-bitemporal-provenance-and-historical-modes.md) | Bitemporal provenance and explicit historical modes    | Accepted |
| [0003](0003-authentication-and-administrator-access.md)    | Backend-owned secure sessions and administrator access | Accepted |
| [0004](0004-deterministic-rng-and-simulation-contracts.md) | Deterministic RNG and versioned simulation contracts   | Accepted |
| [0005](0005-real-data-and-no-fake-data-policy.md)          | Real-data-only production policy                       | Accepted |

## Record format

Every ADR contains:

- status and decision date;
- context and constraints;
- the decision;
- consequences and operational requirements;
- alternatives rejected;
- conditions that would justify revisiting it.
