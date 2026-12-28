# Runtime data sources and coverage

Status: built-in baseline adapters available; disabled until explicit operator review  
Last reviewed by the implementation team: 2026-07-15

The application never treats a provider response as an unattributed fact. Every fetch is
archived by SHA-256, parsed by a versioned adapter, and linked to normalized observations.
Operators can disable any provider or source without changing prediction code.

## Built-in baseline adapters

| Purpose | Provider resource | Rights/access posture | Known limits |
| --- | --- | --- | --- |
| World Cup 2026 fixtures and official results | FIFA calendar API configured by competition and season IDs | Public, unauthenticated structured endpoint used by FIFA properties. Fetch conservatively with a descriptive user agent. Production operators must independently re-check current FIFA terms before enabling it. | No contractual SLA or public response-schema version. No licensed lineup, injury, player, xG, or detailed-event feed. Original publication timestamps are absent. |
| Historical men's full internationals | `martj42/international_results` `results.csv` | Dataset repository declares CC0 1.0. | Community-maintained; scores include extra time and exclude shootouts. Match-level original publication timestamps are absent. |

Human-readable FIFA fixture/result conflicts can be checked against
<https://www.fifa.com/en/tournaments/mens/worldcup/canadamexicousa2026/articles/match-schedule-fixtures-results-teams-stadiums>.
The historical dataset and CC0 declaration are at
<https://github.com/martj42/international_results>.

Registration never implies approval. `world-cup-api register-providers` creates both
providers and their sources disabled. An operator records a real review time with
`review-provider` and must pass `--enable` explicitly.

## Score semantics

FIFA's main score field is stored as the final score. For normal-time results it is also
the 90-minute score. For matches labelled as extra time or penalties, the application
does not invent a regulation score; `score_a_90` and `score_b_90` remain null unless a
verified source supplies them. Blind evaluation fails closed when the required
regulation result is unavailable.

## Historical knowledge policy

Two different evidence policies are intentionally supported:

- `as-known`: a moving dataset fetch contributes only after this system first observed
  and ingested it. An absent original publication timestamp is not fabricated.
- `reconstructed`: the GitHub resolver selects the last repository commit strictly before
  the prediction cutoff and records its commit time, SHA, API evidence URL, and raw
  resolver-response hash. Rows after the target cutoff and the target result remain
  excluded. The snapshot is visibly labelled reconstructed.

A moving `master` CSV is never treated as proof of what the repository contained at an
earlier cutoff. A reconstructed run without commit-pinned publication evidence fails
closed.

## Deliberately unavailable without licensed configuration

Lineups, injuries, suspensions, player metrics, real-match event data, provider xG,
market consensus, weather, and club form are not inferred from the baseline sources. The
API returns explicit coverage gaps and the frontend lowers completeness/confidence. The
detailed visual timeline is a model realization from the locked prediction, not a claim
that its events occurred in the real fixture; anonymous model roles are used when no
verified player feed exists.

## Fetch and provenance controls

- Descriptive user agent, configurable URLs, rate ceiling, timeout, bounded retries, and
  exponential backoff.
- Conditional request support, maximum response size, content-type/schema validation,
  duplicate/content-hash detection, and parser-drift failure states.
- Create-only content-addressed local/S3 raw archive; hashes are verified on repeat use.
- Provider/source/parser/fetch IDs, source-event/publication/first-observed/ingestion and
  validity times, payload/raw hashes, confidence, attribution, and field evidence.
- Source health, coverage, last success, conflicts, append-only resolution decisions,
  administrator kill switches, and audit records.
- Synthetic records are accepted only in explicitly labelled automated-test scope and are
  rejected from production snapshots.

## Production activation checklist

- Re-review provider terms, license, attribution, retention, and resource identifiers.
- Configure durable immutable S3-compatible storage and least-privilege credentials.
- Register, review, and explicitly enable only approved sources.
- Run a dry sync; inspect fixture/result counts, raw hashes, parser status, conflicts, and
  timestamp completeness.
- Cross-check a sample against the official human-readable schedule.
- Publish predictions only after leakage, completeness, and probability-normalization
  gates pass.
