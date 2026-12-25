# Independent prediction boards — implementation contract

This feature is separate from the existing governed forecast board.

## Three-source exact-score agreement

- Publish only a unanimous exact score from exactly three distinct approved providers.
- Each provider must have documented permission for automated API access and exact-score output. Public webpage visibility alone is not authorization.
- Match identity is strict: competition, ISO date, home team and away team. Provider observations must include timezone-aware kickoff timestamps; when the factual fixture source has only a local clock time (as OpenFootball commonly does), all provider kickoff timestamps must agree within 15 minutes and collection must occur before the earliest provider kickoff. Normalization is limited to case and whitespace; aliases require a separately reviewed mapping table.
- Missing, stale, future-dated, duplicate, mismatched or dissenting observations block publication.
- Published records must be append-only and immutable. Corrections require a new version/event, never an overwrite.
- This initial layer contains pure validation rules only. It does not fetch provider data, store predictions, publish results or enable scraping.

## Internal high-confidence selections

- Uses internal model probabilities only; it never reads external prediction tips.
- Requires at least three model families to agree on the same 1X2 outcome.
- Requires settled out-of-sample calibration evidence: at least 300 observations, expected calibration error <= 0.05, Brier skill at least 1% better than the matched baseline, and accuracy lower confidence bound >= 0.65.
- Requires average probability among agreeing models >= 0.70.
- These are conservative initial policy defaults, not claims that the models currently pass. No candidate is publishable without a real calibration report.
- This initial layer contains a pure decision function only; it does not create public predictions or change the existing engine.

## Date collection and settlement contract

The future scheduler will process selected ISO dates (today, tomorrow, weekends and arbitrary future dates), discover factual fixtures from permitted fixture sources, and refresh predictions only within each provider's documented update window and before kickoff. Settlement will use trusted final-score observations, wait for a confirmed full-time result, and mark exact-score hits green and misses red. Postponed, abandoned, conflicting or unverified results remain unsettled.

## Activation gates

1. Verify three independent exact-score providers, API contracts, terms, pricing and commercial display rights.
2. Implement provider adapters and secrets through Secret Manager, never source control or frontend variables.
3. Add isolated Firestore collections and security rules for source observations, agreement decisions, high-confidence snapshots and settlements.
4. Add read-only public endpoints and separate frontend routes/calendar.
5. Add a separate scheduled job with idempotency, rate limits, retries, monitoring and no writes to existing forecast collections.
6. Pass unit, Firestore emulator, frontend, integration and operational tests before deployment.

The existing forecast routes, daily job, archive and model governance remain unchanged.
