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

Provider and licensing review (25 December 2026):

- Sportmonks exposes a documented Correct Score probability market and official API.
  Its current Terms of Service and enterprise licensing guidance make public display,
  caching and redistribution dependent on the applicable written plan/permission.
- API Dados Futebol exposes a documented most-likely-scores API. Its published terms
  permit commercial websites and applications within plan limits, while prohibiting
  resale or redistribution of raw data as another API/database.
- Footlab AI exposes an official prediction API with five likely scorelines and
  probabilities. API access requires its Elite plan. Its published terms prohibit
  massive automated access and extraction/resale, and describe partner football data
  as for personal use through the service. It is therefore not cleared for our public
  website without written permission.
- Forebet displays public correct-score predictions but no officially documented API
  or verified permission for automated collection was found.

Thus, three technically documented API candidates now exist, but only API Dados
Futebol's published terms clearly authorize commercial website use within plan limits.
Provider collection and public publication remain disabled until the necessary
written display/storage rights are confirmed for each selected provider, the third
provider is approved, and credentials are configured securely. No credentials belong
in source control or frontend bundles.

## 2. High-confidence internal selections

This is a separate 1X2 selection layer over internal model outputs. The current
implementation requires fresh fixture provenance, an upcoming fixture, the same top
1X2 outcome from all available model families, a minimum probability of 75%, and at
least two supporting model families, including at least one of Elo or logistic ML so
the selection is not supported only by the related Poisson/Dixon–Coles pair. Every
supporting model must have at least 300 evaluated matches and 30 distinct dates in BOTH
rolling and walk-forward holdout windows, with at least 1% Brier-score improvement over
its matched baseline and log loss no worse than baseline in each window. The 75% threshold is conservative but remains a provisional
policy value that must be reviewed against settled live performance before enabling
public production.

Only 1X2 selections are published by this first implementation. A model's 1X2
performance cannot authorize an over/under, BTTS or correct-score confidence claim.
Current exact-score matrices are produced by Poisson and Dixon–Coles; Elo and logistic
ML are not treated as exact-score models.

High-confidence publications are stored in separate append-only SQLite/Firestore
collections and settled in a separate append-only collection using trusted factual
results. Green means the selected 1X2 outcome matched the final result; red means it
did not. Unsettled matches remain pending. The daily job integration is controlled by
HIGH_CONFIDENCE_ENABLED and defaults to false. Its failures are isolated so they do not
fail or roll back the existing core forecast publication. The read-only endpoint is
/api/v1/high-confidence/by-date. The website page/calendar is a later UI stage; the
endpoint and pipeline are not enabled in production yet.

## 3. Date navigation and settlement

Both features will have independent date-based read APIs and UI pages supporting a
calendar date, today, tomorrow and weekend navigation. The selected date refers to the
fixture's local calendar date (Africa/Lagos for the public site), not collection time.
Collection runs daily and refreshes future fixtures only while permitted and before
kickoff. Final results must be reconciled against trusted factual match sources. Green
means the full published scoreline exactly matched the final score; red means it did not.
Unsettled matches remain pending. Settlement never edits the original prediction.

## 4. Rollout gates

The current feature branch contains the provider-neutral agreement decision function,
high-confidence candidate builder, isolated append-only publication and settlement
storage, a default-off daily-job integration, a read-only date endpoint, and a separate
high-confidence website page with date selection and Saturday/Sunday shortcuts. It does
not yet contain provider network adapters, a three-provider collection schedule, or
the external-agreement website page. No external provider data is being collected.

Before public activation:
- Obtain and record written public-display/storage rights for each external provider.
- Confirm all three provider models and fixture coverage are independent and compatible.
- Add provider adapters and an auditable date-based collection process.
- Build the external-agreement date-calendar page and verify both pages' browser/API behavior.
- Validate high-confidence live performance before setting HIGH_CONFIDENCE_ENABLED=true.
- Complete the existing Cloud Armor/load-balancer readiness work before expanding the
  public API surface in production.

The feature flag remains false by default. Nothing in this branch has been deployed or
merged, and existing production routes, models, schedule and published forecasts remain
unchanged.
