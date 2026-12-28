# ADR 0002: Bitemporal provenance and historical modes

Status: Accepted  
Date: 2026-07-15

## Context

Blind historical prediction must answer two different questions:

1. What did this installation demonstrably know before kickoff?
2. What can now be reconstructed as having been public before kickoff?

They are not equivalent. The application may ingest an old article today whose
page states that it was published before a historical match. Using it can be useful
for reconstruction, but reporting the prediction as a contemporaneously archived
forecast would be misleading.

Provider records are also corrected over time. A single updated-at timestamp cannot
represent both when a fact applied in the world and when this system learned each
revision.

## Decision

Store immutable observations and typed facts with two temporal dimensions:

- valid time: when the claim applies in the football world;
- recorded time: when a particular revision was current in this system.

Additionally preserve source_event_at, published_at, first_observed_at,
ingested_at, last_checked_at, source ID, raw hash, and parser version. Unknown
publication times remain unknown.

Every historical snapshot declares exactly one knowledge mode.

### As-known mode

The system uses only evidence demonstrably available to this installation by the
selected cutoff:

- first_observed_at is at or before cutoff; and
- when published_at is present, it is also at or before cutoff; and
- the fact's valid interval makes it applicable to the feature definition.

If raw bytes were fetched before cutoff but parsing completed later, eligibility may
be based on the immutable fetch evidence, with that rule recorded in the validator.

### Reconstructed mode

Later observation is allowed only when durable source evidence supplies a credible
published_at at or before cutoff. The snapshot, prediction, evaluation, UI, and
aggregate metrics must be labeled reconstructed.

When published_at is absent, a later-observed record is ineligible. An administrator
cannot invent a publication timestamp to make it eligible.

### Current prediction mode

For a future match, the selected cutoff is the actual prediction timestamp. The
same eligibility machinery applies, and the published prediction preserves the
snapshot even if sources or kickoff times later change.

## Snapshot and lineage requirements

A DataSnapshot is an append-only content-addressed manifest. It stores cutoff,
knowledge mode, ordered fact revisions, source hashes, resolution-policy versions,
code/configuration versions, completeness, and a manifest hash.

Every derived feature records input observation IDs and the latest input
publication/observation time. Feature computation accepts a snapshot ID rather than
an unrestricted match record.

Predictions, simulations, explanations, and evaluation records reference immutable
snapshot and model identifiers. Source corrections create new observations and
snapshots, never edits to a historical publication.

## Leakage enforcement

- Outcome and post-match event tables are inaccessible to the feature database role.
- Blind APIs use DTOs that contain no result fields.
- The prediction is locked transactionally before the reveal command is permitted.
- Training materializes temporal features before joining labels.
- Every transformation, including imputation and calibration, is fitted within
  walk-forward training folds.
- A versioned LeakageValidation report blocks publication on any failure.
- Poisoned-future tests cover results, rankings, injuries, events, odds, and later
  tournament state.

## Consequences

Benefits:

- honest distinction between archived and reconstructed predictions;
- reproducible answers to what was believed at a point in time;
- source corrections do not rewrite evaluation history;
- leakage rules can be tested and audited.

Costs:

- more storage and more complex queries;
- provider timestamp quality becomes a visible limitation;
- resolution and snapshot manifests require canonical ordering;
- some historical matches cannot support strict evaluation.

## Alternatives rejected

Filtering only on match date was rejected because later-published facts can describe
an earlier valid date.

Filtering only on provider publication time was rejected because a system cannot
claim it used information that it had never observed in an archived live forecast.

Overwriting normalized rows was rejected because it destroys the knowledge history
required for audit and reproducibility.
