-- Region x patch x role x champion summary for EUN/KR backfill participants.
-- Denominator for pick_rate_pct is total role participations in the same (region, patch, role).
WITH counts AS (
    SELECT
        region,
        patch,
        role,
        champion_id,
        champion_name,
        max(champion_ko) AS champion_ko,
        count(*) AS games,
        sum(win) AS wins
    FROM participants
    GROUP BY region, patch, role, champion_id, champion_name
),
rates AS (
    SELECT
        *,
        sum(games) OVER (PARTITION BY region, patch, role) AS role_participants,
        wins * 1.0 / games AS p,
        1 + 3.8416 / games AS denominator
    FROM counts
)
SELECT
    region,
    patch,
    role,
    champion_id,
    champion_name,
    champion_ko,
    games,
    wins,
    role_participants,
    games * 100.0 / role_participants AS pick_rate_pct,
    CASE WHEN games >= 30 THEN p * 100 END AS win_rate_pct,
    CASE
        WHEN games >= 30 THEN 100 * (
            p + 3.8416 / (2 * games)
            - 1.96 * sqrt(p * (1 - p) / games + 3.8416 / (4 * games * games))
        ) / denominator
    END AS wilson_low_pct,
    CASE
        WHEN games >= 30 THEN 100 * (
            p + 3.8416 / (2 * games)
            + 1.96 * sqrt(p * (1 - p) / games + 3.8416 / (4 * games * games))
        ) / denominator
    END AS wilson_high_pct
FROM rates
ORDER BY
    region,
    CAST(split_part(patch, '.', 1) AS INTEGER),
    CAST(split_part(patch, '.', 2) AS INTEGER),
    role,
    games DESC,
    champion_name
