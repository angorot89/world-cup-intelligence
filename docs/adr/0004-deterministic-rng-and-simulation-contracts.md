# ADR 0004: Deterministic RNG and simulation contracts

Status: Accepted  
Date: 2026-07-15

## Context

Users must be able to replay a watched match with the same seed, while large
parallel Monte Carlo jobs must not accidentally reuse correlated random streams.
Determinism depends on more than an integer seed: input ordering, RNG algorithm,
engine code, floating-point libraries, configuration, and contracts can all change
outputs.

The renderer must never generate authoritative events or consume private Python
objects whose shape changes without versioning.

## Decision

All authoritative stochastic generation occurs on the backend. Every SimulationRun
records:

- root seed as an unsigned integer;
- RNG algorithm and implementation version;
- engine and simulation-contract versions;
- prediction, data, lineup/scenario, rules, and configuration snapshot IDs;
- ordered input-manifest hash;
- code revision, dependency lock hash, and execution architecture where exact
  bitwise replay requires it.

If a user does not supply a seed, the server creates one using an operating-system
cryptographic source and returns it with the run.

### Substream derivation

Derive independent deterministic substream seeds with SHA-256 over a canonical
encoding of:

- root seed;
- engine version;
- namespace such as tournament, match, possession, shot, injury, or penalties;
- stable entity/run identifier;
- occurrence index.

Never use Python's process-randomized hash, unordered set/dictionary iteration,
worker index, or task completion order as random input. Sort canonical inputs before
hashing and sampling.

Use a named NumPy Generator/BitGenerator version for backend sampling. Parallel
workers receive distinct derived substreams. Numba code must consume the same
explicit state or a separately versioned deterministic implementation.

### Replay levels

Exact replay means the saved timeline is played again byte-for-byte.

Regeneration means the engine recomputes a timeline from recorded inputs and seed.
It is guaranteed only for the recorded engine/RNG/dependency compatibility range.
When an engine changes, the old saved timeline remains replayable and the new run
receives a new version.

### Simulation contract

Pydantic models are the source for a versioned JSON Schema. TypeScript contracts are
generated and checked for drift in CI.

Every event envelope contains:

- contract version, simulation ID, event ID, and monotonic sequence;
- match clock and event type;
- acting team/player and optional secondary actor;
- normalized pitch and ball coordinates;
- event duration and outcome;
- xG when applicable, score after event, importance, and commentary token.

Events are persisted before being announced over WebSocket. Consumers tolerate
duplicate envelopes, reject out-of-order state application, and backfill missing
sequences through REST.

The PixiJS renderer interpolates supplied state. It may choose visual easing and
camera movement, but cannot choose possession, shots, goals, cards, injuries,
substitutions, or results.

## Statistical validation

Fixed-seed tests assert exact event sequences within a supported engine version.
Property tests assert invariants across many seeds. Distribution tests compare
detailed-event outcome, score, and xG marginals with the frozen match prediction
using declared tolerances.

Tournament aggregation tests compare single-process and parallel execution. Results
must be independent of chunk size and worker completion order, subject to the
documented numeric precision policy.

## Consequences

Benefits:

- reliable same-run replay and auditable stochastic outputs;
- safe parallelization without accidental stream reuse;
- renderer and backend can evolve through explicit contract versions;
- old publications remain playable after engine upgrades.

Costs:

- exact regeneration requires preserving more environment metadata;
- random stream namespaces and canonical ordering require design discipline;
- saved timelines consume storage;
- changing an algorithm intentionally changes regenerated output and requires a new
  version.

## Alternatives rejected

A single mutable global RNG was rejected because concurrency and unrelated feature
changes would alter downstream draws.

Browser-side authoritative random generation was rejected because it would fork the
statistical source of truth and make auditing difficult.

Seed-only reproducibility claims were rejected because a seed without versions and
ordered inputs is insufficient.
