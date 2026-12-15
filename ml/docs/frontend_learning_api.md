# Frontend continuous-learning TCP contract

Every operation uses the existing frame and `{"tag":string,"data":object}` envelope. Success is `{"tag":same,"success":true,"data":...}`. Failure is `{"tag":same-or-null,"success":false,"error":{"code":string,"message":string}}`. Requests remain sequential on persistent connections.

Canonical category-map keys are `software_engineering`, `machine_learning_ai`, `data_science_analytics`, `cybersecurity`, `electrical_engineering`, `mechanical_engineering`, `biomedical_engineering`, `information_technology_systems`, `computer_engineering`.

## Classification

The existing request is unchanged. Non-abstaining results add `modelVersion` (string), complete finite `[0,1]` `probabilities` and `uncertainty` maps, and `overallUncertainty`. Abstentions add `modelVersion` and `learningMetadata.zeroFeatureAbstention=true`, with no fabricated maps. Existing bot validation permits additive fields.

## Candidates

`learning_candidate` data is exactly `{"candidates":[...]}`. Each item requires `id`, `company`, `role`, `applicationUrl`, `status`, `categories`, and `modelVersion`; `location`, `locations`, and `datePosted` are optional. Classified/no-category items require complete maps and overall uncertainty; abstentions may omit them.

Success is a reservation with `reservationId`, `status=pending`, null `pollId`, `candidateId`, `internshipId`, `title`, `normalizedTitle`, `titleGroup`, `modelVersion`, `selectionMethod`, original `candidate`, and ISO `createdAt`, `updatedAt`, `expiresAt`. Methods are `uncertainty`, `random_exploration`, or `zero_feature`.

`learning_candidate_confirm` data is exactly `{"reservationId":"uuid","pollId":"poll-id"}` and returns the confirmed reservation. Equivalent confirmation is idempotent. `learning_candidate_cancel` data is exactly `{"reservationId":"uuid"}` and returns the cancelled/current reservation.

Send internships successfully posted since the last poll. Distinct groups allow unlimited simultaneous polls. Confirm only after poll creation; cancel on failure. Unconfirmed reservations expire after 30 minutes.

Candidate errors: `INVALID_CANDIDATES`, `INVALID_CANDIDATE`, `LEARNING_DISABLED`, `NO_ELIGIBLE_CANDIDATE`, `INVALID_CONFIRMATION`, `RESERVATION_NOT_FOUND`, `RESERVATION_NOT_ACTIVE`, `POLL_ALREADY_RESERVED`, `INVALID_CANCELLATION`.

## Feedback

`learning_feedback` data has these required fields:

```json
{
  "submissionId":"stable-uuid","pollId":"poll-id","reservationId":"uuid",
  "internshipId":"i1","company":"Example","title":"Novel Intern","applicationUrl":"https://example/job",
  "modelVersion":"v1","originalClassifications":["software_engineering"],"selectionMethod":"uncertainty",
  "pollOpenedAt":"2026-12-12T18:00:00Z","pollClosedAt":"2026-12-13T18:00:00Z",
  "validVoters":3,
  "categoryVotes":{"software_engineering":3,"machine_learning_ai":0,"data_science_analytics":0,"cybersecurity":0,"electrical_engineering":0,"mechanical_engineering":0,"biomedical_engineering":0,"information_technology_systems":0,"computer_engineering":0},
  "noneOfAboveVotes":0,"invalidBallots":0
}
```

Optional fields are `location`, complete `originalProbabilities`, and complete `originalUncertainty`. Counts are nonnegative integers; every option is at most `validVoters`; category totals may exceed voters. Times require zones and closing must follow opening. Exclude bots/ineligible/duplicate voters and ballots combining None with categories before aggregation.

Success includes `feedbackId`, `state` (`accepted_training`, `accepted_evaluation`, `rejected`, `pending_review`), nullable `partition`, `resolvedLabels`, complete nullable `labels`, `reasons`, and `idempotent`. On outage, retry the equivalent logical payload with the same submission ID. It never counts twice. Errors: `INVALID_FEEDBACK`, `INVALID_TIMESTAMP`, `INVALID_VOTE_COUNT`, `INVALID_RESERVATION`, `RESERVATION_MISMATCH`, `CONFLICTING_SUBMISSION`, `DUPLICATE_POLL`.

## Status, events and management

`learning_status` data is `{}`. It returns authoritative enablement; active/previous versions; feedback/reservation/new-example counts; threshold/remaining values; pending/current job; and last training/promotion/rollback results. When disabled, stop candidate requests but submit already-confirmed polls.

`learning_events` accepts optional `after` numeric string and `limit` 1–500. It returns `events` with stable `id`, `type`, `createdAt`, `data`, plus `nextCursor`. Persist the cursor after processing. Events include `training_started`, `training_completed`, `training_failed`, `candidate_evaluation_completed`, `candidate_promoted`, `activation_failed`, and `rollback_completed`. Polling is retry-safe; there are no unsolicited messages.

The following require `authorization` equal to `ML_LEARNING_MANAGEMENT_TOKEN` in data:

| Tag | Other exact fields | Success data |
|---|---|---|
| `learning_enable`, `learning_disable` | none | `enabled`, `changed` |
| `learning_train` | none | `jobId`, `snapshotId`, `state=queued` |
| `learning_promote`, `learning_rollback` | `modelVersion` | active/previous version |
| `learning_feedback_review` | `feedbackId`, `action`; optional `labels`, `reason` | feedback state/partition |

`learning_models` uses `{}` and returns `activeModel`, `previousModels`, and entries. Review actions are `approve`, `reject`, `correct`, `invalidate`; correction labels contain all categories with `0`, `1`, or `null`. Training acknowledges immediately.

Errors include `UNAUTHORIZED`, `TRAINING_ALREADY_ACTIVE`, `RETRAINING_THRESHOLD_NOT_MET`, `TRAINING_COOLDOWN`, `MODEL_NOT_FOUND`, `MODEL_NOT_ELIGIBLE`, `ROLLBACK_TARGET_NOT_RETAINED`, `ACTIVATION_FAILED`, `FEEDBACK_NOT_FOUND`. During activation, use existing fallback/reconnect behavior. Never turn fallback or model predictions into verified labels.

