# API

The OpenAPI document is generated from Django using:

```sh
cd backend
uv run python manage.py spectacular --file ../docs/api/openapi.yaml --validate --fail-on-warn
```

`GET /health/live/` checks the process without querying the database. `GET /health/ready/` checks PostgreSQL and returns 503 when unavailable. Both return a minimal status with `Cache-Control: no-store`, without dependency diagnostics. Responses include `X-Request-ID` for local diagnosis.

`GET /api/v1/schema/` exposes implemented endpoints for the enabled configuration. Production defaults closed; explicitly enabling public accounts/staff retains verified-owner checks, model permissions, CSRF/Origin and no-store. `/staff/` is an editorial interface, not a public write API. See the [editorial workflow](../configuration.md#local-editorial-workflow) and production controls.

## Guest catalogue

All catalogue endpoints are read-only, anonymous, `Cache-Control: no-store`. They return only explicitly selected public fields, without drafts, evidence notes, users, editorial reasons or audit records.

| GET path under `/api/v1/` | Parameters | Result |
| --- | --- | --- |
| `companies/` | `locale`, `q`, `limit`, `cursor` | Company page |
| `companies/{uuid}/` | `locale` | Company |
| `companies/by-slug/{slug}/` | `locale` | Company by localized slug |
| `cases/` | `locale`, `company_id`, `limit`, `cursor` | Published case previews |
| `cases/{uuid}/` | `locale`, `limit`, `cursor` | Current publication, sources and event page |
| `cases/by-slug/{slug}/` | `locale`, `limit`, `cursor` | Same case detail by localized slug |

`locale` defaults to `de`; only `de` and `en` are accepted. Company search accepts up to 200 characters. Names, aliases and product names use NFKC, case folding and whitespace normalization. Exact matches rank above prefixes, then substrings; within each group company names precede aliases, then products. Alternative spellings such as `Mueller` need a verified alias; there is no inferred transliteration or merging of companies/contracts. Company responses include distinct product/contract-party context.

Lists use `{ "results": [...], "next": null | "opaque cursor" }`. Default size is 20, maximum 50. Send the returned cursor with the same locale, limit and query/filter; cursors expire after one hour and are signed. Companies order by relevance/name/UUID; cases by latest publication or separately confirmed event, then UUID. Detail pagination applies only to the event history (event date, confirmation time, UUID); sources and current conditions are not paginated. Events from previous sealed versions remain on the same case page; events do not appear as independent feed entries.

Programmatic company creation does not make it public. A successful editorial save opens the company and its aliases/relations atomically, including companies without cases. Existing companies remain private until saved by an editor. Public company slugs and case slugs after the first publication are permanent; renaming does not change URLs. Cases require a current sealed `Publication` and must not be withdrawn; company filtering uses the publication's catalogue snapshot, not mutable draft relations.

Case sources, conditions, companies, products and contract parties come from the current publication snapshot. `process_status`, `confirmation`, `source_freshness`, action `availability` and computed action `state` are separate. Once review is due, freshness is `stale`. An action's official URL is returned only when its effective state is `open`; stale/unknown/today/expired/closed states retain sources and explanations. A date-only deadline retains `instant: null`; its calendar state is evaluated in its IANA timezone. An expired deadline never changes the proceeding status. `check_available` is true for a published interactive case with a definition; freshness and action availability remain separate.

Invalid/unknown/repeated query parameters, unsupported locales and invalid cursors return safe **400**; unknown/private/withdrawn entries return **404**; database failure returns **503**. The local gateway also converts an unreachable or timed-out API upstream to a safe JSON 503. Error bodies contain `code`, a safe localized `message`, and `request_id`. An unavailable database is never an empty successful page. Internal dependency diagnostics are not exposed.

Generate the frontend contract with `npm run api:generate` in `frontend/`. `npm run api:check` checks it against the committed schema-derived types.

## Guest case check

`GET /api/v1/cases/{uuid}/check/?locale=de` starts a current sealed interactive case. It returns the publication UUID as `definition_version`, revision number, first question and a standard masked `csrf_token`; Django also sets the CSRF cookie. Only DE/EN locales are accepted, with DE as default. Hidden, withdrawn, unknown and information-only cases return 404.

`POST` to the same path accepts exactly these three fields (maximum UTF-8 JSON body: 32 KiB):

```json
{
  "definition_version": "11111111-1111-4111-8111-111111111111",
  "mode": "check",
  "answers": { "contract": true }
}
```

Use same-origin credentials and `X-CSRFToken` from GET. Standard Django CSRF and Origin/Referer validation applies to every anonymous POST. Client-supplied outcomes, amounts and other top-level fields are rejected. `mode` is `check` or `estimate`; the server enters the optional calculation only after preliminary eligibility. Omitted answers are unanswered; `null` explicitly means unknown. Decimal answers use strings, dates use `YYYY-MM-DD`, and lists contain stable option IDs. Unknown question IDs are rejected. Every POST replays the graph, validates reachable answers and removes answers from abandoned branches. No guest answer is saved to a database, session or application log.

Responses include `state` (`question`/`complete`), `mode`, `canonical_answers`, `visited_question_ids`, translated visited `questions`, the current `question` or `result`, and a CSRF token. Use the returned canonical answers for the next request. The DTO does not disclose the rule graph, golden scenarios, drafts, evidence notes or audit. A complete result separates `outcome` (`preliminary_match`, `not_match`, `insufficient_data`), explained reasons with sources, source freshness, proceeding status, review time, actions/deadlines and optional estimate. Stale/unknown evidence caps the outcome at `insufficient_data`, prunes monetary answers and disables calculation without changing the proceeding. Estimates contain integer `amount_minor` in EUR, named method version, period, assumptions and sources; missing or unsupported inputs produce no amount and an explanation.

Changed publication UUID returns **409 `RULESET_CHANGED`**; the client must explicitly restart. Invalid input returns **400**, CSRF/Origin failure **403**, rate limit **429** with `Retry-After: 60`, PostgreSQL/Valkey/API failure **503**. All responses use `no-store` and safe errors. POST uses an atomic Valkey counter: 120 requests per 60 seconds for each case/client pair, under `anspruchradar:checks:v1:`, with TTL and an HMAC of the effective client address. The gateway overwrites client IP headers. Counter failure closes POST with 503; GET and information pages remain readable when Valkey alone fails.

The wizard's answers live only in the root client provider's memory. Language navigation requests the same revision in the other language. Reload, cancellation of the check or closing the tab clears answers; cancelling a pending request retains input. Share uses the clean case page, never check answers, tokens or search parameters. See [definitions and calculations](../configuration.md#case-check-definition-version-1) for editorial bounds and the isolated synthetic verification command.

## Guest discovery

All discovery endpoints use DE by default, accept only `locale=de|en` in query parameters and return `no-store`. Answers, selector state, search text and pagination cursors travel in POST bodies. A standard CSRF cookie/token is obtained through GET; every anonymous POST requires `X-CSRFToken` and the normal Origin/Referer checks. Body limit is 32 KiB. The three POST endpoints share one atomic 120-request/60-second quota per effective client address under `anspruchradar:discovery:v1:` with HMAC keys and TTL. Counter failure returns 503; no guest answers are stored in Valkey, database records, sessions or application logs.

| Method and path | Body / response |
| --- | --- |
| GET `/api/v1/discovery/` | Current opaque version, CSRF token, first question or an explained unconfigured empty catalogue |
| POST `/api/v1/discovery/` | `definition_version`, `answers`, optional `limit` (20 default, 50 maximum), `cursor`; replayed question or candidate page |
| POST `/api/v1/discovery/options/` | Same version/answers, `question_id`, optional `q` (200 characters), `limit`, `cursor`; matching options and selected option labels |
| POST `/api/v1/discovery/handoff/` | Version/answers plus `case_id` and `case_definition_version`; compatible proposed answers for that case only |

Discovery responses contain `state` (`question`/`complete`), `configured`, `canonical_answers`, visited IDs and translated questions, the current question or `results`/`next`, a catalogue limitation notice and `as_of`. Services and companies are dynamic UUID selectors, separate from scalar enum/list questions and their 30-choice limit. Selections require unique available UUIDs and remain subject to the 32 KiB request limit; omitted answers pause the graph, `null` means unknown and `[]` means explicitly none. Branches are traversed completely within the published definition's limits. Abandoned answers are pruned; a company selection outside a changed service scope is re-asked. Options use NFKC/case folding and verified aliases, with exact matches ahead of prefixes and substrings. Selected options remain identifiable across pages and search.

Candidates require the current sealed, non-withdrawn case and an explicitly published discovery profile. Confirmed criterion mismatches are excluded; unknowns remain explained candidates. `selection_state` is `criteria_match` or `needs_clarification`, not a legal outcome. Within those groups ordering is stable by normalized localized title and UUID. Each candidate retains its own case UUID, company/product/contract context, explanations and sources, review freshness, process status and independent actions/deadlines. Information-only and stale/closed cases remain marked; there is no aggregate entitlement or amount. A company without cases and an empty result describe the database limitation.

The opaque discovery version hashes the published definition and the same materialized public option/profile snapshot used by evaluation. Significant changes return 409 `RULESET_CHANGED`; changing freshness with time is recalculated separately. Cursors are signed, expire after an hour and bind to version, canonical answers, locale, query and page size using an HMAC scope rather than embedding answers. Option cursors bind to the preceding selector context, so selecting a row preserves pagination within the same service scope.

Handoff returns `case_id`, its publication UUID, title/paths and `proposals` (`question_id`, label, typed value, localized display value and source question label). The server recomputes candidacy and requires explicit matching semantic key/version/scope and compatible value domains. Incompatible or out-of-range values are not proposed. The interface shows these proposals, then calls handoff again on confirmation before passing approved values through the unchanged S03 check API. An existing private check is not silently overwritten. A brand selection never substitutes for a contract answer.

Invalid input/unknown fields return 400, CSRF 403, unavailable handoff target 404, changed versions 409, quota 429 with `Retry-After: 60`, and database/counter/API dependency failure 503. Errors are not successful empty lists. The current interface is JavaScript-based, memory-only and noindex; sharing points to the clean discovery entry page.


## Closed browser account and owner-only API

The local gateway proxies the pinned allauth 65.20.1 browser protocol at `/_allauth/browser/v1/`. Its bundled OpenAPI schema generates `auth-schema.d.ts` (`npm run auth:check`). Allauth owns signup/login/logout, verification/resend, reset/change password, confirmed email replacement, password reauthentication. Cookies are Django sessions; no JWT/browser token storage is used. Functional email links require an explicit action. Production routes default closed and are enabled explicitly by public feature flags after release approval. All endpoints are no-store and standard CSRF/Origin protected; private data never enters public share or metadata.

Private routes require a verified owner: 401 without login, 403 for unverified email, identical 404 for foreign/unknown records, 409 for conflicts or changed rules, 429 for real limits and 503 for dependencies/keys/ciphertext. Unsupported locale (DE default, EN supported), unknown fields/parameters and bodies over 32 KiB return 400. Lists use results/next cursors (20 default, 50 max).

| Method / path | Contract |
| --- | --- |
| GET/PATCH `/api/v1/preferences/` | Identity/locale/CSRF; PATCH accepts only locale |
| GET `/api/v1/watches/` | Own company interests, independent event/reminder consent flags |
| PUT/DELETE `/api/v1/watches/{company_uuid}/` | Idempotent; PUT accepts only events/reminders, initially false |
| GET/POST `/api/v1/saved-checks/` | Own history; creation requires UUID Idempotency-Key |
| GET/PATCH/DELETE `/api/v1/saved-checks/{uuid}/` | Own snapshot; PATCH/DELETE require quoted integer If-Match |
| POST `/api/v1/saved-checks/{uuid}/recheck/` | If-Match plus optional current definition_version; prepare/confirm compatible proposals |

Save creation/update accepts only flow (`case`/`discovery`), optional case_id, definition_version, mode (`check`/`estimate`) and answers. The server replays the same published engine, cleans abandoned branches, derives status and stores encrypted historical states in both languages. Owners, outcomes, sums and mappings are rejected as input. Responses separate record_version, payload_version, definition_version, saved timestamps, historical state and current restrictions. Old results do not change when read. A completed record may be explicitly updated or copied; unfinished edits require a separate draft. Changing rules keeps the old record historical; recheck proposes only explicitly semantic/version/scope/type/range-compatible values. Confirmation rechecks the version before the regular case/discovery replay, and a later save creates a new record. Historical discovery retains the whole list; GET detail pages it using a cursor bound to own record/version. Current per-candidate restrictions are separate from historical reasons.

The encrypted idempotency receipt rejects different content under the same key and prevents a retry from resurrecting a deleted record. Foreign and unknown UUIDs remain indistinguishable. Watch removal does not imply account deletion. Event/reminder settings separately control queued emails; the inbox remains available when email is disabled. Account export, closure and technical retention are described below; final release acceptance remains separate.


## Owner notifications and scoped email opt-out

GET `/api/v1/notifications/` lists only the verified owner's non-deleted items, with DE default/EN, signed cursor pagination (20/50), no-store, translated title/summary, confirmation date, sources, historical deadlines, current case paths company context, and separate `email_state`, `possible_duplicate`, `withdrawn`, `case_available`, `stale` and `changed` flags. It excludes editorial reasons, users, answers, addresses, tokens and ciphertext. PATCH `/api/v1/notifications/{uuid}/` accepts only `{ "read": true|false }`; DELETE removes the item and cancels any not-yet-started email. Minimal deduplication receipts prevent resurrection. Standard private CSRF/Origin, 32 KiB, 401/403/foreign-or-unknown 404/429/503 rules apply. These idempotent read/delete actions do not require SavedCheck's If-Match header.

GET `/api/v1/email-unsubscribe/` sets a standard CSRF cookie/token and changes nothing. POST accepts only `token` and optional `confirm` (false previews scoped company/category targets; true disables exactly those choices). Every anonymous POST enforces standard CSRF/Origin, bounded JSON and an atomic 120/60-second HMAC client quota in `unsubscribe`. The signed link is valid for 30 days and bound to the watch consent version and current verified primary email; it cannot authenticate, delete data or change unrelated choices. Invalid/expired/revoked links return 404, invalid input 400, CSRF 403, quota 429 and dependencies 503. GET scanners cannot unsubscribe.

Email links use `/de/benachrichtigungen/abbestellen/` or `/en/notifications/unsubscribe/` with a fragment token, cleared into shared tab memory after hydration. They carry no token in query, share, metadata or storage. Confirmation is explicit; public SSR/no-JS explanation points to Radar settings. Inbox routes are `/de/radar/mitteilungen/` and `/en/radar/notifications/`. Public case event DTOs additionally identify append-only editorial withdrawal with `withdrawn`; the original historical event is retained and marked.

## Closed data lifecycle and editorial intake

POST `/api/v1/account/export/` accepts an empty object after verified-owner session authentication and a library reauthentication within five minutes. It returns a version 1 JSON attachment assembled completely in a temporary `/tmp` file before transmission. It contains the owner's account/email settings, companies/permissions, decrypted historical saved checks and inbox. Password hashes, authentication secrets, tokens, keyrings, editorial evidence notes and foreign data are excluded. Key/disk/database failures return 503 rather than a partial successful document. Export has a separate HMAC quota of 2/hour, in addition to existing private limits.

The file also includes account role/activity metadata and the owner's minimal `privacy_history` of deletions/permission changes, without session identifiers or idempotency request keys.

POST `/api/v1/account/close/` requires `confirm=true`, the displayed account UUID as `expected_owner_id`, a UUID `Idempotency-Key` and the same recent reauthentication. The UUID asserts the expected authenticated owner; it cannot select another account. A stale confirmation after switching accounts returns 409 `ACCOUNT_CHANGED`. A 202 response means access was revoked and DB cleanup requested, not that cleanup has finished. Sessions fail authentication immediately; not-yet-started deliveries are cancelled. Cleanup targets 24 hours with durable DB scheduling. Staff or protected editorial-history accounts return 409 `EDITORIAL_ACCOUNT_REQUIRES_OPERATOR`; stale reauthentication returns 409 `REAUTHENTICATION_REQUIRED`. After revocation, retries may return 401 and never create another cleanup request. Existing private CSRF/Origin, no-store and bounded-body rules apply. Export is available before closure, not after.

GET `/api/v1/editorial-signals/` only sets CSRF state; it is not a listing. POST accepts `{ "url": "https://…", "description": "…" }`, each at most 2000 characters, DE-default/EN `locale`, a UUID `Idempotency-Key` and standard anonymous CSRF/Origin. Only HTTP(S) URLs without credentials are accepted, with no server fetch or public publication. Accepted committed records return 202 `{ "accepted": true }`; conflicting reuse 409, invalid input 400, quota 429, missing dependencies/keys 503. The separate HMAC client quota is 5 POSTs/600 seconds; bodies are bounded at 32 KiB. No files/contact field/public detail or list exists. Production intake defaults disabled and requires the explicit public signal gate.

Public company/case DTOs additionally contain `indexing_allowed`; company DTOs include `updated_at`. Editorial approval defaults false, and case approval is part of the immutable publication/fingerprint. The global indexing gate remains false; `/sitemap.xml` is intentionally empty, while robots permits reading noindex. No private or interactive-step URLs enter candidate sitemaps. Case public modification dates include confirmed event withdrawals.

Allauth remains the pinned browser protocol. SMTP failure no longer rejects a registration/reset that has been durably queued; replies remain non-enumerating and do not claim the email was delivered. A DB/encryption failure rolls back and returns 503. The library continues to own verification, expiry, reset, password reauthentication and verified staff access.

## Consented first-party measurement

GET/PUT `/api/v1/analytics/consent/` and POST `/api/v1/analytics/events/` use no-store, 32 KiB strict JSON and standard CSRF/Origin checks, including anonymous PUT/POST. GET supplies `csrf_token`, `enabled`, `allowed`, current `notice_version`, `revision`, `context`, grant/expiry, `withdrawal_pending` and `erasure_pending`. Reads create no measurement identity. A revoked browser cookie is cleared when a previously lost withdrawal response is reconciled.

Background reads use GET with `csrf=0`: `csrf_token` is empty and no CSRF cookie is written, so a delayed response cannot overwrite a secret rotated by login. The default GET bootstraps CSRF only when an explicit mutation needs a cookie; PUT/POST retain the same library CSRF/Origin enforcement.

PUT accepts `allowed` (a JSON boolean), the displayed context/revision and optional notice version/adult declaration. Positive choice requires `adult=true` and the current `notice_version`; negative choice requires neither and does not depend on the quota counter or subject key. Positive changes have a separate 20/minute quota. A stale context or revision returns 409 rather than authorizing the newly signed-in subject. Unverified owners can read or withdraw but cannot opt in. Guest and account history are never linked. New permission rotates a revoked/expired identifier, never extends an existing guest grant past its original 90 days, and starts measuring only the next new operation.

POST accepts exactly `event_id`, `flow_id`, `name`, `scenario`, `locale`, `grant`, `revision`, `context`. Scenarios are `case-check`/`case-discovery`; names are `scenario_open`, `action_start`, `result_success`, `action_error`, `action_cancel`. Subjects, synthetic status and receipt time are server-owned. No answers, email, amounts, client timestamp, URLs or free text are accepted. A reused event ID with changed content returns 409. A committed intent returns 202 `{accepted:true}`; this does not confirm downstream delivery. The independent intake quota is 120/minute. Dependency or bounded-queue failure returns 503.

The DB outbox is capped at 10,000 pending intents and expires after 23 hours from original receipt. Delivery retries retain the same namespaced event ID/time; broker publication leases are bounded. Withdrawal and account closure atomically cancel pending events and create durable erasure instructions. Collection can be disabled while erasure and privacy cleanup continue. The receiver receives only an independent HMAC pseudonym and bounded event metadata. Account export includes safe permission history and adult/terms self-declaration metadata, never pseudonyms, secrets or cookies.

Public signup supplements the pinned allauth JSON protocol with `X-AnspruchRadar-Declaration: anspruchradar-terms-2026-10-30-v1`. The interface sets it only after the required adult/terms checkbox. Missing or stale declaration returns 400 `ACCOUNT_DECLARATION_REQUIRED`. This is a self-declaration, not age verification; no birth date is collected. The vendored allauth schema covers library fields; this project-specific header is an additional guard. Terms acceptance and optional analytics consent are separate.

GET `/health/operations/` returns only `{status:"ok"|"unavailable"}` with no-store, using 503 for missing/stale backup, independently signed offsite copy, journal export, failed retention or overdue cleanup/erase/event jobs. `/health/ready/` remains the database readiness check. Operational details stay in private files and authorized editorial views.
