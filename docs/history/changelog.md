# Changelog — historical record

This file records dated implementation and verification milestones. It is not a current-state snapshot or task tracker. Use the [documentation index](../README.md) for current system behavior, and consult each dated [verification report](verification-reports/README.md) for the revision exercised at that time.

## Developer log

### 2025-08-21 — Project planning baseline
- Initial architecture, source, storage, and language decisions recorded in the decision log.

### 2025-08-24 — Hosting and database decisions
- Recorded an initial local SQLite and hosting direction. Later scheduler and local-runtime decisions supersede parts of this baseline; see [architecture decisions](../decisions/decisions.md).

### 2026-08-27 — Dashboard-first pivot
- Recorded the dashboard-first direction and Celery/Redis orchestration decisions.

### 2026-08-27 — Local configuration and parity baseline
- Recorded an early four-setting hot-reload design and an initial local development layout. These are historical choices; see the current [configuration reference](../reference/configuration.md) and [local development guide](../operations/local-development.md).

### 2026-08-28 — Stage 3 and Stage 4 milestones
- Recorded early feature and CI milestones. The test tree and current CI gates have since changed; see [Testing and CI](../operations/testing.md).

### 2026-09-13 — Local Release 1.0 implementation baseline
- Recorded Telegram delivery, frontend cutover, analytics, Agent, backup/restore, CI hardening, and local operational validation at that revision.
- Telegram live delivery with external test credentials remained deferred.

### 2026-09-14 — Release status and lockfile follow-up
- Recorded frontend lockfile metadata updates and Release 1.0's completion-with-exception status.

### 2026-10-02 — Release 1.1 cost guardrails
- Added provider/model price snapshots and a warning-only monthly budget estimate based on token telemetry.
- Recorded backend/API/UI tests for pricing, budget thresholds, missing prices, and persistence errors. Live Telegram delivery remained disabled in the integration run.

### 2026-10-12 — Frontend toolchain audit remediation
- Upgraded `vitest` and `@vitest/coverage-v8` from 3.2.6 to 4.1.11; updated the lockfile, including `source-map-js` 1.2.2.
- On Node 20.19.0 / npm 10.8.2, `npm ci`, audit, lint, typecheck, 106 tests across 22 files, coverage, and Client/Ops builds passed. The audit reported zero vulnerabilities.
- Coverage at that revision: 94.47% lines, 90.63% statements, 85.11% functions, and 87.43% branches. The build still emitted the existing JavaScript chunk-size warning.

### 2026-12-30 — Phase 1: CI audit remediation, VN extraction, and safe Telegram default
- **Frontend (`frontend/`)**: Resolved `npm audit` advisories (`npm audit fix`, `vite@7.3.8`, `vitest@4.1.12`, `@vitest/coverage-v8@4.1.12`, `jsdom@31`, `zod@4`), and updated `frontend/src/routes/config.tsx` validation for Zod v4. `npm audit --audit-level=high`, `npm run lint`, `npm run typecheck`, `npm run test:coverage` (22 test files), `npm run build:client`, and `npm run build:ops` all passed.
- **Crawler (`src/services/scrawler.py`)**: Added Google News RSS redirect/batchexecute URL resolution (`resolve_google_news_url`) and wired `readability-lxml` fallback (`_extract_with_readability`) into `extract_content`; verified 5/5 articles extracted in a live Google News VN RSS batch (`query="technology"`).
- **Config (`.env.example`)**: Changed default `TELEGRAM_ENABLED` from `true` to `false`.
- **Verification**: `ruff check src/ tests/` passed, `mypy --python-version 3.12 src/` passed (62 files), `pytest tests/ --cov=src --cov-report=term-missing -q` passed (336 passed, 6 skipped, 87% coverage), and `go vet ./... && go build ./cmd/newsctl` passed.

### 2026-12-30 — Phase 3: Release 1.2 Source Expansion
- **Source Adapters (`src/services/source_adapters.py`, `src/services/scrawler.py`)**: Defined canonical `SourceAdapter` contract, `map_entry_to_article`, `dedup_articles`, `GoogleNewsAdapter`, `HackerNewsAdapter`, `RedditAdapter` (RSS/Atom + JSON), and `CustomRssAdapter` with per-source `CircuitBreaker` (`get_source_breaker`) and telemetry fields (`source_type`, `circuit_state`).
- **Validation & API (`src/config_validation.py`, `src/api/routes/sources.py`, `src/services/source_catalog.py`)**: Added `validate_custom_rss_url` and `validate_source_url` for `google-news://`, `hacker-news://`, `reddit://`, and `http(s)://`; exposed `source_type`, `circuit_state`, and adapter-aware `/api/sources/{source_id}/test`.
- **Frontend (`frontend/src/components/SourceManager.tsx`, `frontend/src/types/api.ts`)**: Rendered `source_type` and `circuit_state` badges and connectivity test feedback in `/sources`.
- **Verification**: Backend `ruff check src/ tests/`, `mypy --python-version 3.12 src/` (63 files), and `pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=85 -q` passed (372 passed, 6 skipped, 89.02% coverage); Frontend `npm audit --audit-level=high` (0 vulnerabilities), `npm run lint`, `npm run typecheck`, `npm run test:coverage` (23 files, 112 tests, 91.06% statements / 94.77% lines), `npm run build:client`, and `npm run build:ops` passed.

### 2026-12-30 — Phase 4: Release 1.3 News Intelligence
- **Schema & Models (`src/repositories/migrate.py`, `src/models/`, `src/repositories/`)**: Added SQLite migration v10 extending `summaries` (`headline`, `key_points_json`, `impact`, `source`, `entities_json`) and `articles` (`cluster_id`, `duplicate_of`, `entities_json`) backward-compatibly, plus `article_feedback` and `feedback_audit_events` tables (`ArticleFeedback`, `FeedbackRepository`).
- **AI & Intelligence (`src/services/synthesizer.py`, `src/services/intelligence.py`, `src/worker/tasks.py`)**: Updated `SynthesizerService` to emit Pydantic-validated structured JSON summaries with clean fallback and non-opted-out feedback hints; added deterministic cross-source story deduplication (`deduplicate_similar_stories`, `select_primary_articles`) and entity extraction (`extract_entities`, `populate_article_entities`) wired into `pipeline_run`.
- **API & Frontend (`src/api/routes/feedback.py`, `src/api/routes/articles.py`, `src/api/routes/summaries.py`, `frontend/src/`)**: Added `/api/articles/{article_id}/feedback`, `/api/feedback/stats`, and `/api/feedback/audit`; exposed structured summary, cluster, entity, and feedback fields in API responses; rendered structured summaries, entity/cluster badges, and 👍/👎 + opt-out controls in Client Feed & Summaries UI.
- **Verification**: Backend `ruff check src/ tests/`, `mypy --python-version 3.12 src/` (67 files), and `pytest tests/ --cov=src --cov-report=term-missing --cov-fail-under=85 -q` passed (387 passed, 6 skipped, 89.42% coverage); Frontend `npm audit --audit-level=high` (0 vulnerabilities), `npm run lint`, `npm run typecheck`, `npm run test:coverage` (24 files, 115 tests, 91.17% statements / 87.26% branches / 85.91% functions / 94.74% lines), `npm run build:client`, and `npm run build:ops` passed.
