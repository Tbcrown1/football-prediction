# Independent prediction features — implementation contract

These features are isolated from the existing governed forecast board. They must not
write to, replace, or mutate the core forecast archive or its immutable publications.

## 1. Three-source exact-score agreement

A fixture may be published only when all three configured, independent providers each
supply exactly one fresh pre-match exact-score prediction for the same canonical
competition, calendar date, home team and away team, and all three scorelines are
identical. Missing, duplicate, stale, future-dated, ambiguous or mismatched evidence
must fail closed. Provider adapters must use officially permitted APIs and retain
provider fixture IDs, retrieval timestamps, source timestamps and provenance.

Provider identity is an explicit configuration, not a user-submitted value. Aliased
competition/team names require a reviewed canonical mapping; fuzzy matching is not a
publication rule. Predictions are immutable after kickoff/publication. Revisions must
be represented as separately versioned audit events, never silent overwrites.

The first two investigated API candidates are Sportmonks and API Dados Futebol. A
third independent provider with exact-score API coverage and acceptable licensing has
not yet been verified. Consequently, provider collection and public publication remain
disabled until the third provider is verified and credentials are configured securely.
No credentials belong in source control or frontend bundles.

## 2. High-confidence internal selections

This is a separate selection layer over internal model outputs. A probability threshold
alone is insufficient. At minimum, a selection requires fresh fixture data, an upcoming
kickoff, agreement on the same outcome from at least two independent model families,
and market-specific chronological evidence from at least 300 settled forecasts across
at least 30 distinct dates. Each supporting model must beat its matched historical
baseline on Brier score and not be worse on log loss. Thresholds must be validated per
market; a model's 1X2 performance cannot authorize an over/under or correct-score claim.

Current exact-score matrices are produced by Poisson and Dixon–Coles. Elo and logistic
ML are not treated as exact-score models. No correct-score confidence claim may be
constructed by relabelling a 1X2 probability.

## 3. Date navigation and settlement

Both features will have independent date-based read APIs and UI pages supporting a
calendar date, today, tomorrow and weekend navigation. The selected date refers to the
fixture's local calendar date (Africa/Lagos for the public site), not collection time.
Collection runs daily and refreshes future fixtures only while permitted and before
kickoff. Final results must be reconciled against trusted factual match sources. Green
means the full published scoreline exactly matched the final score; red means it did not.
Unsettled matches remain pending. Settlement never edits the original prediction.

## 4. Rollout gates

The current commit adds pure, fail-closed decision functions and unit tests only. It does
not add provider network calls, new Firestore writes, public API routes, scheduler jobs,
frontend pages or production deployment. Those layers must be introduced in separate
reviewable changes after provider verification, data schema review, market-specific
backtest and Cloud Armor / load-balancer readiness review. Existing production routes,
models, schedule and published forecasts remain unchanged.
