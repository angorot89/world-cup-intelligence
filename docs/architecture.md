# World Cup 2026 Intelligence & Visual Match Simulator

## Production architecture and delivery plan

Status: Proposed foundation architecture  
Last updated: 2026-07-15  
Scope: Required architecture response and the basis for Phase 1

## Repository and environment inspection

At the initial inspection, the workspace contained no application files and was not
yet initialized as a working application repository. Git has since been initialized
for foundation work. The host exposes Node 25.8.1 and Python 3.14.2, Docker is not
installed, and Corepack could not resolve pnpm while network access was restricted.

The project must therefore be reproducible without relying on host tool versions:

- Pin an exact Python 3.12 container and dependency lock.
- Pin a Node LTS version supported by the selected stable Next.js release.
- Pin pnpm through the packageManager field and commit its lockfile.
- Treat Docker Compose as the canonical local integration environment.
- Report Compose verification as unavailable until Docker is installed; do not
  imply that container tests ran.
- Keep production data absent until a licensed or permitted real source is
  configured. Only automated tests may use clearly named fixtures.

## Architectural principles

The statistical prediction engine is authoritative. Tournament simulation consumes
its distributions, and the detailed event engine produces one statistically valid
realization. The visual layer only renders that realization.

The system follows these invariants:

1. Real, attributable data only in production.
2. Immutable raw inputs, snapshots, predictions, and publications.
3. Every historical query has an explicit cutoff and knowledge policy.
4. Completed official results are fixed in future-tournament mode.
5. Numerical models, never an LLM, choose probabilities and events.
6. Aggregate predictions are always distinguished from a watched realization.
7. Missing, stale, conflicting, or reconstructed data is visible to the user.
8. Every stochastic result is reproducible from a recorded engine version,
   configuration, ordered input snapshot, and seed.
9. The first deployment is a modular monolith with enforceable extraction
   boundaries, not a premature fleet of network services.
10. PostgreSQL is the durable system of record. Redis and WebSockets are not.

## 1. Product architecture

The initial deployable architecture has four process types sharing one versioned
Python domain codebase:

    Browser
       |
       v
    Next.js web application and same-origin API proxy
       |
       v
    FastAPI HTTP and WebSocket application
       |                |
       |                +---- Redis: queue, locks, cache, transient progress
       |
       +---- PostgreSQL: canonical data, jobs, snapshots, predictions, timelines
       |
       +---- S3-compatible storage: raw source bytes and large immutable artifacts
       |
       v
    Celery workers: ingestion, features, prediction, backtest, simulations
       ^
       |
    Prefect scheduler and workflow orchestration, introduced with ingestion

The web process renders pages, owns browser interaction, and presents server data.
It contains no prediction, tournament, or event-generation rules. FastAPI exposes
application use cases and read models. Celery tasks call the same application-layer
commands as the API and pass identifiers rather than large provider payloads.
Prefect schedules and observes multi-step ingestion workflows; it does not duplicate
Celery's execution responsibility.

Use a transactional job/outbox table. A command commits its durable intent and
outbox record together, then a dispatcher sends the task. Workers are idempotent and
deduplicate by job key. This prevents a database commit and queue publish from
getting out of sync.

PostgreSQL owns durable simulation status and saved timelines. Redis may publish
progress and recent events for low latency, but reconnecting clients resume from the
last persisted event sequence. Large raw responses and optional compressed replay
artifacts live in S3-compatible storage and are addressed by content hash.

### Read and write paths

Prediction write path:

    Provider fetch -> raw archive -> observations -> canonical facts
    -> snapshot -> features -> model components -> calibration
    -> immutable prediction -> optional publication

Blind-backtest path:

    Match and cutoff -> eligible-data snapshot -> leakage validation
    -> locked prediction -> optional detailed simulation -> explicit reveal
    -> outcome comparison stored separately

Tournament path:

    Official state snapshot + fixed completed results + future match distributions
    -> rule engine -> repeated simulation -> aggregate advancement counters

Watch path:

    Published prediction + lineup/scenario snapshot + root seed
    -> event timeline -> persisted ordered events -> WebSocket or REST playback
    -> PixiJS rendering and React information panels

## 2. Service boundaries

The following are logical modules in one API/worker codebase during the early
phases. Each module owns its tables and exposes application interfaces. Other
modules must not import its persistence implementation.

| Module                        | Owns                                                                           | May consume                                | Must not do                           |
| ----------------------------- | ------------------------------------------------------------------------------ | ------------------------------------------ | ------------------------------------- |
| Identity and administration   | users, roles, sessions, audit actors, provider configuration                   | audit service                              | calculate football outputs            |
| Competition catalog           | tournaments, formats, stages, teams, players, venues, fixtures, official state | normalized facts                           | fetch provider-specific payloads      |
| Ingestion and provenance      | providers, fetches, raw objects, observations, mappings, conflicts             | object storage and provider adapters       | choose model features                 |
| Feature and snapshot engine   | cutoff queries, feature definitions, feature lineage, snapshot manifests       | eligible normalized facts                  | read outcome tables                   |
| Model registry and prediction | component versions, model artifacts, match predictions, calibration            | immutable feature snapshots                | mutate source facts                   |
| Backtesting                   | cutoffs, leakage reports, prediction locking, reveal and evaluation            | prediction service and segregated outcomes | expose outcomes before reveal         |
| Fast match simulation         | vectorized match samples and confidence intervals                              | calibrated match distributions             | animate or change model probabilities |
| Tournament engine             | generic rules, current-state snapshots, advancement aggregation                | official state and match distributions     | resimulate locked official results    |
| Detailed event engine         | possessions, shots, events, team/player state, replay artifacts                | prediction and scenario snapshots          | let the renderer select outcomes      |
| Publication and query         | stable public read models and prediction history                               | all approved immutable outputs             | silently replace a publication        |
| Audit and operations          | audit records, jobs, health, metrics metadata                                  | module events                              | contain domain decisions              |

Cross-module communication uses typed commands, queries, and immutable identifiers.
Background command payloads include a schema version. A module may be extracted into
a network service only when independent scaling, ownership, security, or release
cadence justifies the operational cost.

Initial process placement:

- API process: identity, query endpoints, lightweight commands, WebSocket gateway.
- General worker: ingestion parsing, entity resolution, features, predictions,
  backtests, and moderate simulations.
- Simulation worker queue: CPU-heavy tournament and detailed-event work, separable
  when load requires it.
- Scheduler: Prefect flows for provider refreshes and model/backtest schedules.

## 3. Data-source plan

### Source priority

Use, in order:

1. Official tournament or federation sources.
2. Licensed structured football-data APIs.
3. Reputable datasets with explicit usable licenses.
4. Public sources that explicitly permit automated access.
5. Audited administrator entry.

No scraper is implemented until an API and licensing review has been recorded.
Never bypass login, paywall, captcha, access control, geographic restriction,
robots policy, rate limit, or provider terms.

### Provider-independent contract

Each adapter declares:

- provider and adapter version;
- capabilities and competitions covered;
- entity ID namespace;
- temporal fields the provider actually supplies;
- licensing and attribution requirements;
- request limits and cache policy;
- health-check behavior;
- whether historical revisions and original publication times are available.

Adapters return a common raw envelope and normalized observation schemas. Provider
IDs are translated through EntityMapping and do not leak into domain logic.

The ingestion stages are:

1. Plan a fetch with a stable resource key.
2. Enforce per-provider limits, cache, timeout, retry cap, and circuit breaker.
3. Archive exact response bytes before parsing.
4. Compare content hashes and suppress duplicate parsing.
5. Parse with a recorded parser version.
6. Emit immutable observations and field-level source links.
7. Resolve canonical entities and flag ambiguous mappings.
8. Apply field-specific source precedence while preserving every claim.
9. Publish freshness, coverage, conflict, and source-health read models.

### Initial integrations

Phase 2 should establish a narrow real-data vertical slice:

- official World Cup tournament definition, fixtures, kickoff revisions, and results;
- licensed or clearly licensed historical international match results;
- official ranking observations;
- internally calculated Elo from historical results.

Lineups, injuries, suspensions, player/event data, weather, and optional market
consensus follow only after their coverage, legal use, and timestamp semantics are
verified. A provider coverage matrix identifies missing teams, stages, time ranges,
and metrics. Missing coverage lowers completeness; it never triggers invented data.

Market observations are disabled by default and isolated as an optional component.
Automated extraction has a descriptive user agent, bounded exponential backoff,
conditional HTTP caching, structure-change alerts, a kill switch, and raw-response
retention.

## 4. Data-provenance plan

### Time semantics

All timestamps are timezone-aware UTC. Preserve the provider's original timezone or
text in raw metadata when relevant.

| Field                         | Meaning                                                        |
| ----------------------------- | -------------------------------------------------------------- |
| source_event_at               | When the described real-world event occurred                   |
| published_at                  | When the source says the information became public             |
| first_observed_at             | First time this system obtained evidence of the value          |
| ingested_at                   | When the observation was committed after parsing               |
| valid_from and valid_to       | Real-world interval for which the claim applies                |
| recorded_from and recorded_to | System interval for which that revision was current            |
| last_checked_at               | Most recent verification, not a replacement for first observed |

Do not synthesize an exact published_at value when a provider lacks it. Store its
absence and use the applicable historical policy.

### Immutable provenance chain

- SourceFetch stores request/resource identifiers, response status and selected
  headers, attempt metadata, fetch time, adapter/parser version, and raw hash.
- RawSourceObject stores content-addressed object location, SHA-256, media type,
  byte length, and retention metadata.
- Observation stores provider entity ID, source timestamps, confidence, canonical
  payload hash, and links to the raw object.
- Typed fact revisions reference one or more observations. Merged values preserve
  per-field evidence rather than only the winning provider.
- DataConflict stores competing claims and resolution state.
- ResolutionDecision records policy, actor, reason, and selected evidence.
- ManualOverride is a new observation with actor, reason, and expiry; it never
  overwrites provider history.

A DataSnapshot is an immutable, content-addressed manifest containing:

- purpose and selected cutoff;
- historical knowledge mode;
- canonical ordered fact-revision IDs;
- raw-source hashes and conflict-resolution versions;
- feature-definition and code versions;
- data-completeness report;
- creation time and manifest hash.

A FeatureSnapshot records values, definition versions, input observation IDs, and
the maximum input publication and observation timestamps. A MatchPrediction points
to the exact data and feature snapshots, model/component versions, calibration
version, configuration hash, code revision, and optional seed. PredictionPublication
is append-only, so a refresh creates a new publication rather than changing history.

## 5. Anti-leakage strategy

Historical availability and current truth are separate dimensions.

### Historical modes

As-known mode reproduces what this installation demonstrably knew by the cutoff.
An input is eligible only when its availability time is at or before the cutoff and
the system first observed it at or before the cutoff. If a reliable published_at
exists it must also be at or before the cutoff.

Reconstructed mode permits later ingestion only when durable source evidence proves
the information was published at or before the cutoff. Missing or inferred
publication time is not sufficient. The result is labeled reconstructed in the
snapshot, prediction, evaluation, and UI.

These modes must never be pooled silently in performance metrics.

### Enforcement layers

1. Feature commands require a DataSnapshot ID or an explicit cutoff plus knowledge
   policy. There is no implicit current-time query.
2. A dedicated pre-match repository exposes no outcome, official-result, or
   post-match-event fields.
3. Outcomes live in a separate database schema with a separate read role. The
   feature worker role cannot select it.
4. Derived features propagate their full lineage and latest eligible input time.
5. Actual starting lineups, post-match xG, player ratings, corrected rankings,
   in-match injury knowledge, later fixtures, and late odds are excluded unless
   their pre-cutoff availability is proven.
6. Feature matrices are materialized and frozen before labels are joined.
7. Walk-forward folds fit imputers, encoders, feature selection, model parameters,
   stacking, and calibration only on each fold's training period.
8. Dynamic ratings are retrieved as of the pre-match cutoff; a match updates ratings
   only after its result was available.
9. Blind list/detail APIs use result-free response models. A score must not be sent
   to the browser and merely hidden with CSS.
10. Prediction lock and snapshot hash are committed transactionally before the
    reveal action becomes valid.
11. Evaluation is append-only and cannot modify the locked prediction.
12. LeakageValidation stores rule versions, input evidence, failures, and pass hash.
    Any failure blocks prediction publication and model promotion.

Tests insert attractive sentinel future data for each prohibited category and prove
that features do not change. Additional tests cover cutoff equality, kickoff
rescheduling, time zones, delayed parsing, source corrections, reconstructed
labeling, train/calibration separation, and result-free API serialization.

## 6. Prediction-engine design

### Baseline

The first evaluable model contains:

- A dynamic Elo or Glicko-style rating with opponent strength, match importance,
  diminishing goal-margin effect, neutral venue, home advantage, recency,
  confederation adjustment, and uncertainty.
- A Poisson score model with Dixon-Coles low-score dependence. Backtests may later
  compare bivariate Poisson and negative-binomial alternatives.
- A deterministic ensemble contract producing expected goals, a normalized
  scoreline matrix, 1X2 probabilities, clean-sheet and both-score probabilities,
  and knockout qualification probability where applicable.

The score matrix is the common source for outcome probabilities and fast simulation.
Probability normalization and score-tail truncation error are explicit and tested.

### Later components

- Gradient-boosted outcome and expected-goal models using chronological features.
- Player-availability deltas relative to the likely replacement and tactical role.
- Bounded, evidence-based tactical matchup adjustments.
- Optional de-margined market consensus captured strictly before cutoff.
- Trained stacking or blending followed by multiclass calibration.

Each component stores raw output and version. The ensemble stores weights, raw and
calibrated outputs, disagreement, completeness, and uncertainty. Calibration uses
walk-forward out-of-fold predictions. Model promotion requires leakage tests,
proper scoring-rule comparison, calibration evidence, and reproducible artifacts.

Confidence is not another outcome probability. It summarizes data completeness and
freshness, model disagreement, rating uncertainty, and calibration support. It is
reported as low, medium, or high with reasons and never as a guarantee.

An explanation generator receives only approved structured outputs, feature
contributions, provenance, freshness, and missing-data fields. It cannot call a
numeric write path, alter probabilities, invent facts, or select an outcome.

## 7. Event-engine design

The fast match engine and detailed event engine have different jobs:

- The fast engine vectorizes thousands of draws from the calibrated score/outcome
  distribution for probabilities and tournament simulation.
- The detailed engine creates one watchable possession and event timeline.

For a detailed run:

1. Freeze prediction, lineup/scenario, rules, and engine configuration.
2. Derive deterministic random substreams from a root seed.
3. Sample a natural, representative, upset, or explicitly custom scenario from the
   prediction distribution.
4. Generate semi-Markov possessions using team quality, player roles, tactics,
   zone, score state, fatigue, cards, time, and prior state.
5. Generate shots from location, angle, body part, assist type, pressure, and
   goalkeeper response.
6. Condition or reconcile the timeline with the sampled scoreline without changing
   the aggregate prediction.
7. Apply substitutions, injuries, cards, added time, extra time, and penalties
   through versioned competition rules.
8. Persist the complete ordered timeline and aggregate statistics.

The event-state machine validates monotonic clocks, coordinate bounds, active-player
membership, substitution limits, score transitions, card state, possession
transitions, extra-time eligibility, and shootout consistency.

Across a large validation set, detailed simulations must reproduce target outcome,
score, and expected-goal marginals within declared statistical tolerances. If they
do not, engine promotion is blocked. One watched result remains one conditional
draw, never a replacement for the aggregate prediction.

## 8. Two-dimensional rendering architecture

The versioned SimulationEvent contract contains event and simulation IDs, sequence,
match time, event type, actors, normalized pitch coordinates, ball coordinates,
duration, outcome, xG where applicable, score after event, importance, commentary
token, and contract version.

PixiJS owns:

- pitch, players, ball, movement trails, tactical zones, shot paths, and effects;
- interpolation between authoritative event coordinates;
- formation- and ball-aware off-ball positioning;
- camera transforms and animation timing.

React owns:

- scoreboard, clock, commentary, statistics, controls, charts, bracket, and forms;
- TanStack Query server state;
- React Hook Form and Zod validation;
- accessible non-canvas controls and mobile layout.

Zustand owns only transient playback state: play/pause, rate, scrub position,
camera, overlays, and selected event. It never becomes the durable simulation
store. Scrubbing reconstructs state from persisted checkpoints plus ordered events.

The API serves metadata and paged/chunked events over REST. WebSocket sends job
progress and new persisted event sequences. Messages carry sequence numbers;
clients reconnect with the last sequence and backfill through REST. Uneventful
segments may be compressed in playback time, but match time and statistics remain
authoritative.

Every watch page displays both:

- aggregate calibrated prediction and simulation count; and
- watched score, scenario label, root seed, and event-engine version.

## 9. Database entity plan

Use UUID primary keys, timezone-aware UTC timestamps, foreign keys, explicit unique
constraints, and Alembic migrations. Prefer typed relational columns for queryable
domain state; JSONB is appropriate for immutable provider payload metadata,
versioned manifests, and bounded model/configuration documents.

| PostgreSQL schema | Principal entities                                                                                                                                                                                                                                                       |
| ----------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| identity          | User, Role, UserRole, Session, CsrfToken or session token metadata                                                                                                                                                                                                       |
| competition       | Tournament, TournamentFormat, Stage, Group, Team, Player, Coach, Venue, Match, MatchParticipant, OfficialResult, GroupStanding, KnockoutSlot                                                                                                                             |
| provenance        | DataProvider, DataSource, SourceFetch, RawSourceObject, Observation, ObservationFieldSource, EntityMapping, DataConflict, ResolutionDecision, ManualOverride, ParserVersion, SourceHealthCheck                                                                           |
| football          | TeamRatingSnapshot, PlayerRatingSnapshot, SquadSnapshot, LineupSnapshot, InjuryObservation, SuspensionObservation, FormationObservation, TeamFormSnapshot, PlayerFormSnapshot, RankingSnapshot, WeatherObservation, VenueObservation, HeadToHeadMatch, MarketObservation |
| modeling          | DataSnapshot, DataSnapshotItem, FeatureDefinition, FeatureSnapshot, FeatureValueLineage, ModelVersion, ModelComponentVersion, MatchPrediction, MatchPredictionComponent, PredictionConfidence, PredictionExplanation, PredictionPublication                              |
| simulation        | SimulationRun, SimulationConfiguration, SimulatedMatch, SimulationEvent, SimulationCheckpoint, SimulationPlayerState, SimulationTeamStatistics, TournamentSimulationSummary, TeamAdvancementProbability                                                                  |
| backtest          | BacktestRun, BacktestMatch, PredictionCutoff, LeakageValidation, ActualOutcomeComparison, EvaluationMetric, CalibrationBucket                                                                                                                                            |
| operations        | Job, JobAttempt, OutboxMessage, ProviderSyncRun, AuditLog                                                                                                                                                                                                                |

Phase 1 creates identity, core competition, minimum provenance, operations, and
version-identifier foundations. Later entities arrive with their owning vertical
slice rather than as unused speculative tables.

Important indexes include:

- match kickoff and tournament/stage;
- provider plus external entity ID;
- publication, first-observed, ingestion, valid, and recorded time;
- team/player plus snapshot date;
- prediction cutoff, model version, and publication time;
- simulation ID plus event sequence;
- job state/deduplication key and outbox dispatch state.

Append-only guarantees for raw observations, snapshots, locked predictions,
publications, and evaluations are enforced in application code and critical
database triggers/permissions. Retention policies may archive large artifacts but
must preserve hashes and prediction reproducibility.

## 10. API contract plan

Expose a versioned /api/v1 surface with OpenAPI, generated TypeScript clients,
strict Pydantic responses, cursor pagination, UTC ISO-8601 timestamps, and stable
enumerations. Errors use an RFC 9457-style problem document containing type, title,
status, detail, instance, request ID, and safe field errors.

Long-running POST operations return 202 Accepted with job ID, status URL, and
optional stream URL. Require an Idempotency-Key for expensive or mutating commands.
Simulation-count and custom-scenario inputs are bounded and authorized. GET
responses use ETag where useful.

Primary resources:

- /api/v1/tournaments, /state, /groups, /bracket, /probabilities, /simulate
- /api/v1/matches, /data-sources, /prediction, /prediction-history, /predict,
  /simulate, /head-to-head, /lineups, /availability
- /api/v1/simulations/detailed, /simulations/{id}, /events, /statistics, /replay
- /api/v1/simulations/{id}/stream over WebSocket
- /api/v1/backtests/matches, /backtests, /backtests/{id}, /reveal, /evaluation,
  /metrics, /calibration
- /api/v1/admin/providers, /sync, /source-health, /data-conflicts,
  /model-versions, /publish, /backtests/run, /ingestion/run, /audit
- /health/live, /health/ready, and a separately protected metrics endpoint

Blind routes use distinct result-free schemas. Reveal is an explicit state-changing
command, audited, and valid only for a locked prediction. Public prediction reads
return publication and snapshot metadata, freshness, missing data, and provenance
summary alongside numerical outputs.

WebSocket messages are a small versioned envelope with simulation ID, sequence,
kind, payload, and persisted-at time. The client must tolerate duplicate delivery
and resume safely.

## 11. Monorepo folder structure

The intended structure is:

    .
    ├── apps
    │   ├── web
    │   │   ├── app
    │   │   ├── components
    │   │   ├── features
    │   │   ├── hooks
    │   │   ├── lib
    │   │   ├── stores
    │   │   └── tests
    │   └── api
    │       ├── app
    │       │   ├── api
    │       │   ├── core
    │       │   ├── database
    │       │   └── modules
    │       │       ├── identity
    │       │       ├── competition
    │       │       ├── provenance
    │       │       ├── features
    │       │       ├── prediction
    │       │       ├── backtest
    │       │       ├── tournament
    │       │       └── simulation
    │       ├── alembic
    │       └── tests
    ├── packages
    │   ├── api-client
    │   ├── shared-types
    │   ├── simulation-contracts
    │   └── ui
    ├── services
    │   ├── ingestion
    │   ├── feature-engine
    │   ├── prediction-engine
    │   ├── backtesting-engine
    │   ├── tournament-engine
    │   ├── event-engine
    │   └── model-training
    ├── data
    │   ├── schemas
    │   └── tests
    │       └── fixtures
    ├── infrastructure
    │   ├── docker
    │   ├── monitoring
    │   └── deployment
    ├── docs
    │   ├── adr
    │   └── architecture.md
    ├── scripts
    ├── docker-compose.yml
    ├── Makefile
    ├── package.json
    ├── pnpm-workspace.yaml
    ├── pyproject.toml
    └── README.md

During the modular-monolith phase, service folders contain domain packages and
worker entry points, not separately deployed HTTP services. Dependency rules must
prevent provider code from entering prediction modules and outcome code from
entering features.

## 12. Development phases

### Phase 0: Decisions and access

- Record source licensing, timestamp semantics, official-rule sources, and accounts.
- Accept the architecture and ADRs.
- Select supported pinned versions after dependency compatibility checks.

Gate: no production source is enabled without its access and attribution record.

### Phase 1: Foundation

- Initialize monorepo, pinned toolchains, dependency locks, and configuration.
- Add Next.js, FastAPI, PostgreSQL, Redis, MinIO, and Celery worker foundations.
- Add secure authentication, roles, sessions, CSRF control, and bootstrap command.
- Add core schemas, Alembic baseline, jobs/outbox, and audit records.
- Add health/readiness, request IDs, structured logs, and monitoring hooks.
- Add CI for lint, type checks, unit tests, migrations, contracts, and frontend build.
- Add honest empty states and no production football seed data.

Gate: clean checkout can be configured, migrated, tested, and started using the
documented environment; unauthorized admin commands fail; no secrets reach browser
bundles.

### Phase 2: Real-data ingestion and provenance

- Provider interfaces, official-tournament adapter, historical-results adapter,
  ranking adapter, raw archive, canonical mapping, conflicts, and source dashboard.

Gate: imported values trace to immutable raw hashes, and coverage/freshness is
visible.

### Phase 3: Historical feature store and leakage controls

- Dynamic ratings, recent form, head-to-head, cutoff queries, snapshots, lineage,
  historical modes, and leakage validation.

Gate: poisoned future-data tests pass and an immutable pre-kickoff snapshot can be
inspected.

### Phase 4: Baseline prediction

- Elo, Dixon-Coles/Poisson, score matrix, 1X2, expected goals, confidence, model
  versioning, and immutable publication.

Gate: normalized, reproducible outputs backed by real snapshot data.

### Phase 5: Blind backtesting laboratory

- Score-free selection, cutoff, lock, reveal, comparison, Brier score, log loss,
  ranked probability score, xG error, and calibration dashboard.

Gate: reveal cannot occur before lock; walk-forward metrics and mode labels are
correct. Advanced graphics do not begin before this gate.

### Phase 6: Ensemble model

- Gradient boosting, player availability, bounded tactics, stacking, calibration,
  explanations, and promotion controls.

Gate: out-of-time performance and calibration improve without leakage.

### Phase 7: Tournament engine

- Official current-state snapshot, generic 2026 rules, third-place ranking,
  knockout mapping, fixed completed results, 10k/100k runs, and bracket read model.

Gate: golden rules tests and reproducible advancement probabilities pass.

### Phase 8: Detailed event engine

- Possessions, shots, tactics, cards, substitutions, added time, extra time,
  penalties, checkpoints, and persisted timelines.

Gate: invariant tests and distribution-alignment tests pass.

### Phase 9: PixiJS player

- Pitch, authoritative movement, ball, camera, overlays, timeline, scrubbing,
  playback rates, replay, mobile layout, and scenario labels.

Gate: deterministic browser replay and aggregate-versus-watched distinction pass
Playwright tests.

### Phase 10: Production hardening

- Scheduled refreshes, circuit breakers, backup/restore test, security review,
  observability, performance/load tests, deployment, and runbooks.

Gate: production readiness review and rollback exercise complete.

## 13. Technical risks

| Risk                                                      | Impact                                           | Mitigation                                                                        |
| --------------------------------------------------------- | ------------------------------------------------ | --------------------------------------------------------------------------------- |
| Provider licensing or redistribution restrictions         | Product cannot legally use or show required data | Record terms and attribution before enabling; keep replaceable adapters           |
| Missing original publication timestamps                   | Strict blind reconstruction may be impossible    | Separate as-known and reconstructed modes; fail closed and disclose gaps          |
| Incomplete World Cup/player/event coverage                | Biased or misleading features                    | Coverage matrix, completeness score, team-level fallback, no invention            |
| Official 2026 third-place and knockout mapping complexity | Incorrect tournament probabilities               | Versioned official rules, data-driven format, golden examples and property tests  |
| Sparse, non-stationary international data                 | Poor calibration and overconfidence              | Time decay, uncertainty, walk-forward validation, hierarchical/regularized models |
| Aggregate/event-engine distribution drift                 | Watched matches misrepresent prediction          | Statistical alignment suite and promotion tolerance gates                         |
| Source corrections and kickoff changes                    | Temporal leakage or inconsistent snapshots       | Bitemporal revisions, explicit cutoff, immutable snapshot and correction labels   |
| Entity collisions and team/player aliases                 | Facts assigned to the wrong entity               | Namespaced IDs, reviewed mappings, ambiguity quarantine                           |
| Parallel RNG or dependency changes                        | Same seed does not reproduce                     | Versioned algorithm/substreams, canonical order, locked environment, replay tests |
| 100k-run compute and storage cost                         | Slow requests or database growth                 | Vectorization/Numba, queue limits, online aggregation, persist only selected runs |
| WebSocket loss or duplicate delivery                      | Broken playback                                  | Persist first, sequence events, idempotent client, REST backfill                  |
| Authentication or provider-key exposure                   | Administrative or commercial-data breach         | Server-only secrets, opaque secure sessions, RBAC, CSRF, audit, rate limits       |
| Premature microservices                                   | Operational complexity without value             | Modular monolith and measured extraction triggers                                 |
| Host lacks Docker and registry access                     | Foundation cannot be fully verified locally      | Pin containers; document unverified checks; obtain approved dependency access     |
| Product scope is too broad for one pass                   | Superficial or fake implementation               | Enforce phase gates and vertical acceptance tests                                 |

## 14. External accounts and API keys

No external credential is required to boot the local foundation. Real-data and
production phases will eventually require:

| Need                         | Example category                                               | Required for                                            |
| ---------------------------- | -------------------------------------------------------------- | ------------------------------------------------------- |
| Official tournament access   | FIFA or authorized federation feed/resource                    | fixtures, state, rules, official results                |
| Licensed football API        | Sportmonks or another contracted provider                      | lineups, injuries, formations, player and event metrics |
| Licensed historical dataset  | provider with international coverage and redistribution rights | ratings, form, model training and backtests             |
| Object storage               | S3-compatible bucket credentials                               | immutable raw and replay storage                        |
| Managed PostgreSQL and Redis | chosen deployment provider                                     | production persistence and queues                       |
| Identity provider, optional  | generic OIDC client ID/secret                                  | federated production login                              |
| Error monitoring             | Sentry-compatible DSN                                          | production error tracking                               |
| Traces and metrics           | OpenTelemetry/Prometheus-compatible endpoints                  | observability                                           |
| Weather provider, optional   | licensed weather API                                           | verified pre-match context                              |
| Market consensus, optional   | legally usable market data feed                                | optional ensemble component                             |
| LLM provider, optional       | server-side key                                                | explanation prose only                                  |
| Hosting and CI               | frontend/container/cloud accounts and repository secrets       | deployment                                              |

All provider credentials remain server-side. The browser receives only normalized,
licensed data allowed by the provider contract.

## 15. MVP acceptance checklist

The MVP is not complete until every item below has evidence:

- [ ] Real tournament fixtures are imported from an approved source.
- [ ] Real historical international results are imported from an approved source.
- [ ] Every imported value has retrievable source provenance.
- [ ] A completed match opens in blind mode without the score in any response.
- [ ] The feature engine reconstructs a pre-kickoff data snapshot.
- [ ] Saved leakage validation proves no post-cutoff input was used.
- [ ] The model produces win, draw, and loss probabilities.
- [ ] The displayed 1X2 probabilities total exactly 100 percent after rounding policy.
- [ ] Expected goals and a normalized scoreline distribution are produced.
- [ ] A prediction is immutably locked before reveal.
- [ ] Reveal evaluates the frozen prediction against the actual score.
- [ ] A detailed event timeline is generated from the frozen prediction/scenario.
- [ ] The generated match is watchable on a PixiJS two-dimensional pitch.
- [ ] The same seed, versions, configuration, and snapshot reproduce the same match.
- [ ] A different seed can create another statistically valid outcome.
- [ ] Aggregate probabilities and the watched result are clearly separate.
- [ ] Completed official results remain fixed in future-tournament mode.
- [ ] At least 10,000 remaining-tournament runs complete successfully.
- [ ] Advancement and championship probabilities are displayed.
- [ ] Statistical, leakage, event, and tournament logic have automated tests.
- [ ] Required flows work on desktop and mobile.
- [ ] No invented value is presented as a verified fact.

Evidence should link to the source snapshot, prediction/model versions, CI run,
relevant tests, and UI flow rather than relying on a manual assertion.

## Security, reliability, and observability baseline

- Validate configuration at process startup and redact secrets from logs.
- Keep provider keys in server/worker secret stores only.
- Use least-privilege database roles, RBAC for administration, secure cookies,
  CSRF protection, bounded CORS, input validation, and rate limits.
- Apply timeouts, capped retries, provider circuit breakers, task idempotency,
  deduplication, and cancellation-aware job state.
- Emit structured logs with request, job, snapshot, prediction, simulation, and
  provider-fetch correlation IDs.
- Add OpenTelemetry-compatible traces and Prometheus-compatible metrics for request
  latency, queue delay, job duration, source freshness, failures, simulation
  throughput, and model-serving errors.
- Provide liveness and dependency-aware readiness separately.
- Back up PostgreSQL and object storage metadata, and test restoration.
- Audit provider configuration, manual overrides, model promotion, prediction
  publication, backtest reveal, and administrative access.

## Testing strategy

Each phase adds tests at the boundary it introduces:

- unit and property tests for rating, score, rule, state-machine, and RNG behavior;
- contract tests for adapters, OpenAPI, simulation schemas, and generated clients;
- database tests for migrations, immutability, temporal queries, and permissions;
- integration tests for job/outbox dispatch and Redis/S3 failure behavior;
- explicit poisoned-future leakage tests;
- statistical distribution tests with fixed tolerance and controlled seeds;
- React Testing Library tests for information and error states;
- Playwright tests for blind reveal, simulation playback, scrubbing, bracket use,
  mobile layout, and accessibility;
- load tests for high-count tournament simulation and concurrent replay streaming.

Flaky statistical assertions are avoided by using deterministic seeds, sufficiently
large samples, and analytically justified tolerances.
