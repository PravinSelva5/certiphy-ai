-- Queries over an evaluation database written by `python -m governance_mcp.evals`.
--
-- Run one by hand with:  sqlite3 -header -column evals.db < queries.sql
-- Each query reads the latest_results view, so it reports on the most recent run.
-- To look at an earlier run, replace latest_results with
-- (SELECT * FROM results WHERE run_id = N).
--
-- Read the source column before trusting accuracy. Rows with source
-- 'mirrors_expected' replay recordings that restate the expected label, so they
-- check the deterministic pipeline, not the model. Only 'live' and 'captured'
-- rows measure the classifier.
--
-- Only settled cases are scored. Cases whose expected label is itself debatable
-- (debatable = 1) have NULL in tier_correct, route_correct and act_correct, so
-- they never count towards accuracy, misclassifications or route errors. The
-- debatable_answers query lists them as model answer beside label, unscored.
--
-- Each query starts with a "-- name:" header. The harness loads queries by that name.

-- name: accuracy_by_category
-- Headline accuracy per category, plus an ALL row, over settled cases only.
-- scored counts the settled cases; unscored counts the debatable ones, which
-- AVG skips because their *_correct columns are NULL.
SELECT * FROM (
    SELECT
        category,
        SUM(debatable = 0)                                         AS scored,
        ROUND(AVG(tier_correct), 3)                                AS tier_accuracy,
        ROUND(AVG(route_correct), 3)                               AS route_accuracy,
        ROUND(AVG(act_correct), 3)                                 AS act_accuracy,
        ROUND(AVG(tier_correct * route_correct * act_correct), 3)  AS exact_accuracy,
        SUM(debatable = 0 AND error IS NOT NULL)                   AS errors,
        SUM(debatable)                                             AS unscored,
        SUM(source = 'mirrors_expected')                           AS mirrored
    FROM latest_results
    GROUP BY category
    UNION ALL
    SELECT
        'ALL',
        SUM(debatable = 0),
        ROUND(AVG(tier_correct), 3),
        ROUND(AVG(route_correct), 3),
        ROUND(AVG(act_correct), 3),
        ROUND(AVG(tier_correct * route_correct * act_correct), 3),
        SUM(debatable = 0 AND error IS NOT NULL),
        SUM(debatable),
        SUM(source = 'mirrors_expected')
    FROM latest_results
)
ORDER BY category = 'ALL', category;

-- name: misclassifications
-- Every settled case whose risk tier was wrong, or that errored before producing one.
SELECT
    case_id,
    category,
    expected_tier,
    observed_tier,
    confidence,
    requires_human_review,
    error
FROM latest_results
WHERE tier_correct = 0
ORDER BY category, case_id;

-- name: route_errors
-- Every settled case whose legal route was wrong. Rows with tier_correct = 1
-- are the subtle ones: right tier, wrong route, for example an Annex I system
-- routed under the wrong act or section.
SELECT
    case_id,
    category,
    tier_correct,
    expected_route,
    observed_route,
    expected_act,
    observed_act,
    requires_human_review,
    error
FROM latest_results
WHERE route_correct = 0
ORDER BY tier_correct DESC, category, case_id;

-- name: debatable_answers
-- Every debatable case, model answer beside label. Unscored: the label is a
-- defensible reading, not a settled one, so a disagreement here is a prompt to
-- read the case's debatable note in cases.json, not a miss.
SELECT
    case_id,
    category,
    expected_tier   AS label_tier,
    observed_tier   AS answer_tier,
    expected_route  AS label_route,
    observed_route  AS answer_route,
    expected_act    AS label_act,
    observed_act    AS answer_act,
    confidence,
    error
FROM latest_results
WHERE debatable = 1
ORDER BY category, case_id;
