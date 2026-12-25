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
- Uses per-model, per-outcome top-selection calibration from the existing chronological walk-forward holdout first; if that report is unavailable or stale, it falls back to immutable archived forecasts matched to trusted settled results. Calibration samples are restricted to historical top picks whose model probability was at least 65%, matching the live per-model floor. Each agreeing model must have at least 300 such top-selection observations, expected calibration error <= 0.05, binary Brier skill at least 1% better than the same-sample constant baseline, and a 95% Wilson accuracy lower bound >= 0.65.
- Requires average probability among agreeing models >= 0.70.
- These are conservative initial policy defaults, not claims that the models currently pass. No candidate is publishable without a real calibration report.
- The initial selection market is 1X2 only. Exact-score and goal-market high-confidence labels will require their own market-specific calibration and evidence.
- The internal high-confidence job initially withholds same-day OpenFootball fixtures because their kickoff clock values do not guarantee a timezone. It only publishes future-date fixtures until a timezone-safe kickoff source is available. The three-provider agreement board can handle same-day fixtures because each provider supplies a timezone-aware kickoff timestamp.
- This layer currently contains pure calibration/decision functions only; the separate scheduled archive reader, snapshot storage, public endpoint and page are not yet connected, so it cannot publish high-confidence predictions yet.

## Provider verification register

- API Dados Futebol: its official API documents a pre-match prediction endpoint with ranked exact scores, and its terms permit use in commercial websites and applications within the subscribed plan. The prediction endpoint requires ULTRA or MEGA; ULTRA is currently listed at US$12.99/month with 30,000 requests/month. The API covers 37 competitions and recalculates predictions hourly for matches in the next seven days.
- Betminer: its official v4 API documents fixture-date pagination and a Correct Score market with model probabilities. The adapter accepts only the provider's raw model output and rejects market-blended fallback predictions. Its published Ultra tier is US$88/month and is labelled for commercial apps/sites; RapidAPI credentials are required. The provider advertises 1,216 competitions.
- ExactScore AI: its own OpenAPI 3.1 specification documents a read-only pending/settled prediction API, including exact-score calls, kickoff timestamps and pagination. Its published terms explicitly permit reuse in apps, bots and articles with a backlink. The adapter filters out BTTS-only calls and retains provider identifiers and attribution. It is a smaller independent project with narrower competition coverage, not evidence of a globally top-ranked prediction website.
- These three providers use separately operated prediction systems: API Dados documents its own expected-goals/attack-defence statistical model; Betminer documents its own Dixon-Coles model; ExactScore AI documents its own statistical/AI prediction process. Their model outputs are not blended with each other.
- Sportmonks: its API documents correct-score probabilities, but its standard terms restrict storage/redistribution without prior written consent. Its enterprise permitted-use page is broader. Do not activate it unless the selected plan and written licence expressly permit our public display and internal retention.
- Forebet: public predictions are viewable, but its current terms prohibit commercial reproduction/exploitation without explicit written permission. It is not approved for automated ingestion unless written permission is obtained.
- API-Football's documented prediction output does not include exact-score predictions, so it is not a qualifying source for this board.

## Date collection and settlement contract

The agreement collector processes the next seven Africa/Lagos calendar dates twice daily (or one explicitly requested date for diagnostics), bounded by each provider's actual prediction horizon. Twice-daily collection is deliberate: API Dados recalculates hourly, but its ULTRA plan has a 30,000-request monthly quota. The adapter allows at most 60 scheduled fixtures per selected date and fails closed if that date exceeds the budget; it never silently truncates a fixture list. Betminer probability calls are limited to those API Dados canonical fixtures. The collector should not be placed on the existing three-hour schedule without request-budget monitoring. The API Dados prediction plan documents a seven-day prediction horizon; dates outside any provider's coverage naturally remain empty. The website calendar accepts arbitrary dates, including dates beyond the current provider horizon.

A separate settlement job reads only fresh-source, conflict-filtered completed OpenFootball results. Agreement fixtures are matched using exact team/date identity plus a small reviewed competition-name alias map; internal high-confidence snapshots are matched by the original fixture ID. Ambiguous or unmatched fixtures remain pending. Settlement is stored as a separate append-only event, never by editing the published prediction. Exact-score hits are green and misses red; internal 1X2 selections are green when the selected outcome matches the actual result and red otherwise.

## Subscription and request-budget notes

- API Dados ULTRA: currently US$12.99/month, 30,000 requests/month; exact-score prediction endpoint is included in ULTRA/MEGA and has a seven-day horizon.
- Betminer Ultra: currently US$88/month, approximately 3.43 million requests/month and a 10-requests/second rate limit; its pricing page identifies this tier for commercial apps/sites.
- ExactScore AI: free, no API key, 120 requests per minute; a backlink to the provider is required.
- Estimated fixed paid subscription cost is about US$100.99/month before taxes or overages. Actual API consumption must be measured after a live smoke test; if the selected competition coverage causes the API Dados quota to approach its limit, reduce collection frequency or narrow fixture calls rather than silently exceed the budget.

## Activation gates

1. Verify three independent exact-score providers, API contracts, terms, pricing and commercial display rights.
2. Implement provider adapters and secrets through Secret Manager, never source control or frontend variables.
3. Add isolated Firestore collections and security rules for source observations, agreement decisions, high-confidence snapshots and settlements.
4. Add read-only public endpoints and separate frontend routes/calendar.
5. Deploy three separate Cloud Run Jobs: daily three-provider collection for the next seven local dates, internal high-confidence generation, and independent-result settlement. Schedule them with idempotency, rate limits, retries and monitoring; none writes to the existing forecast collections.
6. Pass unit, Firestore emulator, frontend, integration and operational tests before deployment.

The existing forecast routes, daily job, archive and model governance remain unchanged.
