# ADR 0001: Modular monolith and service boundaries

Status: Accepted  
Date: 2026-07-15

## Context

The product spans provider ingestion, temporal data, prediction, backtesting,
tournament rules, detailed event simulation, and an interactive player. Those areas
have different scaling and integrity requirements, but the initial repository and
team do not justify the operational cost of many independently deployed services.

Starting with unbounded modules would make future extraction difficult and,
critically, could allow feature code to read actual outcomes or provider-specific
payloads directly.

## Decision

Build the backend as a modular monolith deployed initially as an API process and one
or more Celery worker processes from the same code revision.

The logical modules are:

- identity and administration;
- competition catalog;
- ingestion and provenance;
- feature and snapshot engine;
- model registry and prediction;
- backtesting;
- fast match simulation;
- tournament engine;
- detailed event engine;
- publication and query;
- audit and operations.

Each module:

- owns its persistence tables within a named PostgreSQL schema;
- exposes application commands, queries, and domain contracts;
- keeps repositories and provider implementations private;
- may refer to another module by stable identifier and public interface only;
- publishes versioned outbox messages for asynchronous work;
- has tests that exercise its public boundary.

Routes contain transport concerns only. Celery tasks deserialize a small versioned
command, call the same application use case, and report durable job state. They do
not contain duplicate domain logic.

Provider adapters are inside the ingestion boundary. Prediction code cannot import
provider clients. Feature code receives normalized eligible facts and cannot import
outcome repositories. Rendering code receives simulation contracts and cannot
invoke random generation.

PostgreSQL is authoritative. Redis is used for queues, locks, bounded caches, and
transient progress. S3-compatible storage owns raw bytes and large immutable
artifacts. A transactional outbox connects database commits to background dispatch.

## Boundary enforcement

- Organize modules by domain, not by global controller/service/repository folders.
- Add static import rules to CI.
- Give feature workers a database role without outcome-schema read permission.
- Generate TypeScript API and simulation types from the backend contract source.
- Prohibit direct cross-schema writes except through an owning application command.
- Include module-owner and schema-version metadata in jobs and messages.

## Extraction criteria

A logical module becomes a separately deployed service only when one or more are
measured:

- it needs independent CPU or memory scaling;
- it has a distinct security boundary;
- it requires independent releases or ownership;
- its failure isolation is operationally valuable;
- database or deployment contention is observed.

The CPU-heavy simulation queue may be the first extraction candidate. Extraction
must preserve contracts, idempotency, provenance, and reproducibility.

## Consequences

Benefits:

- one transactional database and simpler local development;
- rapid Phase 1 delivery without discarding service boundaries;
- stronger anti-leakage controls than an unstructured monolith;
- API and workers share exactly one implementation of each use case.

Costs:

- CI must actively enforce imports and ownership;
- one deployment can still couple failure domains;
- schema migrations require coordination;
- scaling is initially process/queue based rather than fully independent.

## Alternatives rejected

Independent microservices from day one were rejected because they add networking,
distributed transactions, contract deployment, observability, and local-environment
cost before usage justifies it.

A single layered application with globally shared repositories was rejected because
it provides no credible leakage or extraction boundary.
