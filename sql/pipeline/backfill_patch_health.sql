-- Region x patch operational health and game tempo summary for BI and research.
-- Match-level duration and team objective counts are aggregated at distinct (region, game_id) or team level.
WITH game_level AS (
    SELECT
        region,
        patch,
        game_id,
        first(duration_sec) AS duration_sec
    FROM participants
    GROUP BY region, patch, game_id
),
team_level AS (
    SELECT
        region,
        patch,
        game_id,
        team_side,
        first(team_baron_kills) AS team_baron_kills,
        first(team_dragon_kills) AS team_dragon_kills,
        first(team_tower_kills) AS team_tower_kills,
        first(team_rift_herald_kills) AS team_rift_herald_kills,
        first(team_inhibitor_kills) AS team_inhibitor_kills,
        first(team_champ_kills) AS team_champ_kills
    FROM participants
    GROUP BY region, patch, game_id, team_side
),
game_agg AS (
    SELECT
        region,
        patch,
        count(*) AS games,
        median(duration_sec) AS median_duration_sec,
        avg(duration_sec) / 60.0 AS mean_duration_minutes
    FROM game_level
    GROUP BY region, patch
),
team_agg AS (
    SELECT
        region,
        patch,
        avg(team_baron_kills) * 2.0 AS mean_barons_per_game,
        avg(team_dragon_kills) * 2.0 AS mean_dragons_per_game,
        avg(team_tower_kills) * 2.0 AS mean_towers_per_game,
        avg(team_rift_herald_kills) * 2.0 AS mean_heralds_per_game,
        avg(team_inhibitor_kills) * 2.0 AS mean_inhibitors_per_game,
        avg(team_champ_kills) * 2.0 AS mean_total_kills_per_game
    FROM team_level
    GROUP BY region, patch
),
part_agg AS (
    SELECT
        region,
        patch,
        count(*) AS participants,
        count(DISTINCT puuid_hash) AS unique_players,
        avg(gpm) AS mean_gpm,
        avg(dpm_champ) AS mean_dpm_champ,
        avg(vision_score) AS mean_vision_score,
        sum(CASE WHEN solo_tier = 'UNKNOWN' THEN 1 ELSE 0 END) AS unknown_tier_rows,
        sum(CASE WHEN kill_participation IS NULL THEN 1 ELSE 0 END) AS null_kp_rows
    FROM participants
    GROUP BY region, patch
)
SELECT
    p.region,
    p.patch,
    g.games,
    p.participants,
    p.unique_players,
    g.median_duration_sec,
    g.mean_duration_minutes,
    p.mean_gpm,
    p.mean_dpm_champ,
    p.mean_vision_score,
    t.mean_barons_per_game,
    t.mean_dragons_per_game,
    t.mean_towers_per_game,
    t.mean_heralds_per_game,
    t.mean_inhibitors_per_game,
    t.mean_total_kills_per_game,
    p.unknown_tier_rows,
    p.null_kp_rows
FROM part_agg p
JOIN game_agg g ON p.region = g.region AND p.patch = g.patch
JOIN team_agg t ON p.region = t.region AND p.patch = t.patch
ORDER BY
    p.region,
    CAST(split_part(p.patch, '.', 1) AS INTEGER),
    CAST(split_part(p.patch, '.', 2) AS INTEGER)
