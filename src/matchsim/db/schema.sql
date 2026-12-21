-- Butun saatler UTC (ISO 8601). Tablolar cikarilmaz, gerektikce sutun eklenir.
CREATE TABLE IF NOT EXISTS leagues (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT,
    season INTEGER,
    data_tier TEXT CHECK (data_tier IN ('A', 'B', 'C', 'M'))
);
CREATE TABLE IF NOT EXISTS teams (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    country TEXT,
    league_id INTEGER REFERENCES leagues(id),
    national INTEGER NOT NULL DEFAULT 0,
    logo_url TEXT
);
CREATE TABLE IF NOT EXISTS team_aliases (
    team_id INTEGER NOT NULL REFERENCES teams(id),
    source TEXT NOT NULL,  -- clubelo, api_football, odds, football_data_org, football_data_uk, intl, understat
    source_key TEXT NOT NULL,
    UNIQUE (source, source_key)
);
CREATE INDEX IF NOT EXISTS idx_team_aliases_team_src ON team_aliases (team_id, source);
CREATE TABLE IF NOT EXISTS players (
    id INTEGER PRIMARY KEY,
    api_id INTEGER UNIQUE,
    team_id INTEGER REFERENCES teams(id),
    name TEXT NOT NULL,
    position TEXT CHECK (position IN ('GK', 'DF', 'MF', 'FW')),
    photo_url TEXT,
    sportmonks_id INTEGER
);
CREATE INDEX IF NOT EXISTS idx_players_team_pos ON players (team_id, position);
CREATE TABLE IF NOT EXISTS matches (
    id INTEGER PRIMARY KEY,
    api_id INTEGER UNIQUE,
    competition INTEGER,
    season INTEGER,
    round TEXT,
    leg INTEGER,
    kickoff_utc TEXT NOT NULL,
    home_team_id INTEGER NOT NULL REFERENCES teams(id),
    away_team_id INTEGER NOT NULL REFERENCES teams(id),
    neutral INTEGER NOT NULL DEFAULT 0,
    status TEXT,
    home_goals INTEGER,
    away_goals INTEGER,
    home_xg REAL,
    away_xg REAL,
    xg_source TEXT,             -- understat / fbref / football_data_uk ...; bos = eski kayit
    source TEXT,
    home_ht INTEGER,
    away_ht INTEGER,
    home_sot INTEGER,
    away_sot INTEGER,
    home_red INTEGER,
    away_red INTEGER
);
CREATE INDEX IF NOT EXISTS idx_matches_pair ON matches (home_team_id, away_team_id);
CREATE INDEX IF NOT EXISTS idx_matches_kickoff ON matches (kickoff_utc);
-- takim bazli sayimlar (kademe, son maclar) tum tabloyu taramasin
CREATE INDEX IF NOT EXISTS idx_matches_home ON matches (home_team_id, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_away ON matches (away_team_id, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_comp_season ON matches (competition, season);
CREATE INDEX IF NOT EXISTS idx_matches_comp_kickoff ON matches (competition, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_goals_kickoff ON matches (home_goals, kickoff_utc);
CREATE INDEX IF NOT EXISTS idx_matches_source ON matches (source);
CREATE TABLE IF NOT EXISTS lineups (
    match_id INTEGER NOT NULL REFERENCES matches(id),
    team_id INTEGER NOT NULL REFERENCES teams(id),
    player_id INTEGER NOT NULL REFERENCES players(id),
    is_starter INTEGER NOT NULL,
    position TEXT,
    source TEXT NOT NULL,
    fetched_at_utc TEXT NOT NULL,
    grid TEXT,
    number INTEGER,
    formation TEXT,
    UNIQUE (match_id, player_id, source)
);
CREATE INDEX IF NOT EXISTS idx_lineups_match_team ON lineups (match_id, team_id);
CREATE INDEX IF NOT EXISTS idx_lineups_team_match ON lineups (team_id, match_id);
CREATE INDEX IF NOT EXISTS idx_lineups_player ON lineups (player_id);
CREATE INDEX IF NOT EXISTS idx_lineups_source ON lineups (source);
CREATE TABLE IF NOT EXISTS player_match_stats (
    match_id INTEGER NOT NULL REFERENCES matches(id),
    player_id INTEGER NOT NULL REFERENCES players(id),
    minutes INTEGER, goals INTEGER, assists INTEGER, shots INTEGER, shots_on_target INTEGER,
    xg REAL, saves INTEGER, cards INTEGER,
    rating REAL, rating_ws REAL, key_passes INTEGER, tackles INTEGER, interceptions INTEGER, blocks INTEGER,  -- rating: API-Football olcegi; rating_ws: WhoScored olcegi
    duels_won INTEGER, dribbles_success INTEGER, goals_conceded INTEGER, position TEXT, substitute INTEGER,
    team_id INTEGER REFERENCES teams(id),  -- macta oynadigi takim (transferden etkilenmez)
    UNIQUE (match_id, player_id)
);
CREATE INDEX IF NOT EXISTS idx_pms_match_team ON player_match_stats (match_id, team_id);
CREATE INDEX IF NOT EXISTS idx_pms_team_match ON player_match_stats (team_id, match_id);
CREATE INDEX IF NOT EXISTS idx_pms_player_match ON player_match_stats (player_id, match_id);
CREATE TABLE IF NOT EXISTS soccerdata_scans (
    match_id INTEGER NOT NULL REFERENCES matches(id),
    source TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('scanned', 'scanned_empty')),
    scanned_at_utc TEXT NOT NULL,
    PRIMARY KEY (match_id, source)
);
-- Mac oncesi eksik oyuncular (sakat, cezali, suphe): API-Football /injuries
CREATE TABLE IF NOT EXISTS unavailable (
    match_id INTEGER NOT NULL REFERENCES matches(id),
    team_id INTEGER NOT NULL REFERENCES teams(id),
    player_id INTEGER NOT NULL REFERENCES players(id),
    kind TEXT NOT NULL,           -- 'missing' (oynamayacak) / 'doubtful' (suphe)
    reason TEXT,
    fetched_at_utc TEXT NOT NULL,
    UNIQUE (match_id, player_id)
);
CREATE INDEX IF NOT EXISTS idx_unavailable_match_team ON unavailable (match_id, team_id);
CREATE TABLE IF NOT EXISTS elo (
    team_id INTEGER NOT NULL REFERENCES teams(id),
    date TEXT NOT NULL,
    elo REAL NOT NULL,
    source TEXT NOT NULL,
    UNIQUE (team_id, date, source)
);
CREATE TABLE IF NOT EXISTS odds (
    match_id INTEGER NOT NULL REFERENCES matches(id),
    bookmaker TEXT NOT NULL,
    market TEXT NOT NULL,
    outcome TEXT NOT NULL,
    price REAL,
    captured_at_utc TEXT NOT NULL,
    minutes_before_kickoff INTEGER,
    source_updated_utc TEXT,
    missing INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_odds_match ON odds (match_id);
CREATE INDEX IF NOT EXISTS idx_odds_closing ON odds (match_id, bookmaker, market, minutes_before_kickoff);
CREATE TABLE IF NOT EXISTS predictions (
    id INTEGER PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(id),
    model_version TEXT NOT NULL,
    created_at_utc TEXT NOT NULL,
    seed INTEGER NOT NULL,
    lineup_json TEXT,
    lambda_home REAL, lambda_away REAL,
    p_home REAL, p_draw REAL, p_away REAL, p_over25 REAL, p_btts REAL,
    scores_json TEXT,
    data_tier TEXT,
    locked INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_predictions_match_locked ON predictions (match_id, locked);
-- Dondurulmus tahmin degistirilemez (CLAUDE.md 0.3).
CREATE TRIGGER IF NOT EXISTS predictions_frozen BEFORE UPDATE ON predictions
WHEN OLD.locked = 1
BEGIN
    SELECT RAISE(ABORT, 'prediction is locked');
END;
CREATE TRIGGER IF NOT EXISTS predictions_frozen_delete BEFORE DELETE ON predictions
WHEN OLD.locked = 1
BEGIN
    SELECT RAISE(ABORT, 'prediction is locked');
END;
CREATE TABLE IF NOT EXISTS api_usage (
    date_utc TEXT NOT NULL,
    source TEXT NOT NULL,
    requests INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (date_utc, source)
);
-- Anahtar havuzu: anahtar basina son hata (gecersiz/askida/kota). Anahtarin kendisi saklanmaz, kimligi saklanir.
CREATE TABLE IF NOT EXISTS api_key_status (
    source TEXT NOT NULL,
    key_id TEXT NOT NULL,
    date_utc TEXT NOT NULL,
    status TEXT NOT NULL,
    blocked INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (source, key_id)
);
-- Kullanicinin calistirdigi simulasyonlar; kullanici silene kadar durur.
CREATE TABLE IF NOT EXISTS simulations (
    id INTEGER PRIMARY KEY,
    created_at_utc TEXT NOT NULL,
    home_team_id INTEGER NOT NULL REFERENCES teams(id),
    away_team_id INTEGER NOT NULL REFERENCES teams(id),
    match_id INTEGER REFERENCES matches(id),
    kickoff_utc TEXT NOT NULL,
    match_type TEXT NOT NULL DEFAULT 'league',
    result_json TEXT NOT NULL,
    retrospective INTEGER NOT NULL DEFAULT 0,
    fingerprint TEXT
);
CREATE INDEX IF NOT EXISTS idx_simulations_match ON simulations (match_id, id DESC);

-- Canli mac takibi: mac ici anlik skor, kirmizi kart ve olasilik zaman serisi
CREATE TABLE IF NOT EXISTS live_snapshots (
    id INTEGER PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(id),
    captured_at_utc TEXT NOT NULL,
    minute INTEGER NOT NULL,
    home_goals INTEGER NOT NULL,
    away_goals INTEGER NOT NULL,
    home_red INTEGER NOT NULL DEFAULT 0,
    away_red INTEGER NOT NULL DEFAULT 0,
    p_home REAL NOT NULL,
    p_draw REAL NOT NULL,
    p_away REAL NOT NULL,
    p_over25 REAL NOT NULL,
    p_btts REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_live_snapshots_match ON live_snapshots (match_id, captured_at_utc);

-- Kayitli kuponlar ve ayak bazli sonuc takibi (oz-ogrenme icin)
CREATE TABLE IF NOT EXISTS coupons (
    id INTEGER PRIMARY KEY,
    created_at_utc TEXT NOT NULL,
    name TEXT,
    risk_level TEXT,
    source TEXT NOT NULL DEFAULT 'auto',  -- auto / manual
    combined_prob REAL NOT NULL,
    fair_odds REAL,
    status TEXT NOT NULL DEFAULT 'pending',  -- pending / won / lost / partial
    settled_at_utc TEXT,
    ai_review TEXT
);
CREATE TABLE IF NOT EXISTS coupon_legs (
    id INTEGER PRIMARY KEY,
    coupon_id INTEGER NOT NULL REFERENCES coupons(id) ON DELETE CASCADE,
    match_id INTEGER REFERENCES matches(id),
    sim_id INTEGER,
    kickoff_utc TEXT,
    league TEXT,
    home_name TEXT NOT NULL,
    away_name TEXT NOT NULL,
    pick TEXT NOT NULL,
    market_group TEXT,
    prob REAL NOT NULL,
    data_tier TEXT,
    market_applied INTEGER NOT NULL DEFAULT 0,
    outcome TEXT NOT NULL DEFAULT 'pending',  -- pending / won / lost / void
    actual_score TEXT,
    settled_at_utc TEXT
);
CREATE INDEX IF NOT EXISTS idx_coupon_legs_coupon ON coupon_legs (coupon_id);
CREATE INDEX IF NOT EXISTS idx_coupon_legs_match ON coupon_legs (match_id);

-- Elle girilen puan durumu (otomatik sonucu olmayan turnuvalar): bu andan onceki maclar tabloda sayilir.
CREATE TABLE IF NOT EXISTS standings_base (
    competition INTEGER NOT NULL,
    season INTEGER NOT NULL,
    team_id INTEGER NOT NULL REFERENCES teams(id),
    played INTEGER NOT NULL,
    wins INTEGER NOT NULL,
    draws INTEGER NOT NULL,
    losses INTEGER NOT NULL,
    goals_for INTEGER NOT NULL,
    goals_against INTEGER NOT NULL,
    points INTEGER NOT NULL,
    captured_utc TEXT NOT NULL,
    UNIQUE (competition, season, team_id)
);

-- Dil modeli harcamasi (Faz 5 mac onu yazilari; aylik ust sinir icin)
CREATE TABLE IF NOT EXISTS llm_usage (
    id INTEGER PRIMARY KEY,
    created_utc TEXT NOT NULL,
    provider TEXT NOT NULL,
    model TEXT NOT NULL,
    input_tokens INTEGER,
    output_tokens INTEGER,
    usd REAL NOT NULL
);

-- Yalnızca değişen maç önü tahminleri. Kilitlenen kayıtlar aynen kalır.
CREATE TABLE IF NOT EXISTS forecast_history (
    id INTEGER PRIMARY KEY,
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    at_utc TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL,
    model_version TEXT NOT NULL,
    p_home REAL NOT NULL, p_draw REAL NOT NULL, p_away REAL NOT NULL,
    source_home TEXT, source_away TEXT, blended INTEGER NOT NULL,
    signature TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_forecast_history ON forecast_history(match_id, id);

CREATE TABLE IF NOT EXISTS prematch_xi (
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL,
    first_seen TEXT NOT NULL,
    observed TEXT NOT NULL,
    provider TEXT NOT NULL,
    squad TEXT NOT NULL,
    PRIMARY KEY (match_id, team_id)
);

-- Uzatma ve penaltılar dahil maç sonucundan ayrı tutulan normal süre skoru.
CREATE TABLE IF NOT EXISTS regulation_scores (
    match_id INTEGER PRIMARY KEY REFERENCES matches(id) ON DELETE CASCADE,
    home INTEGER NOT NULL CHECK(home>=0),
    away INTEGER NOT NULL CHECK(away>=0)
);

CREATE TABLE IF NOT EXISTS external_players (
    provider TEXT NOT NULL, external_id TEXT NOT NULL,
    player_id INTEGER NOT NULL REFERENCES players(id) ON DELETE CASCADE,
    PRIMARY KEY(provider,external_id), UNIQUE(provider,player_id)
);
CREATE TABLE IF NOT EXISTS lineup_reports (
    match_id INTEGER NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
    team_id INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
    source TEXT NOT NULL, observed TEXT NOT NULL, starters TEXT NOT NULL,
    PRIMARY KEY(match_id,team_id,source)
);
CREATE TABLE IF NOT EXISTS model_revision (id INTEGER PRIMARY KEY, rev INTEGER NOT NULL);
INSERT OR IGNORE INTO model_revision VALUES(1,0);
CREATE TRIGGER IF NOT EXISTS revise_results AFTER UPDATE OF home_goals,away_goals,kickoff_utc,
    home_xg,away_xg,home_sot,away_sot,neutral,home_team_id,away_team_id,competition,xg_source ON matches
    BEGIN UPDATE model_revision SET rev=rev+1 WHERE id=1; END;
CREATE TRIGGER IF NOT EXISTS revise_inserts AFTER INSERT ON matches WHEN NEW.home_goals IS NOT NULL
    BEGIN UPDATE model_revision SET rev=rev+1 WHERE id=1; END;
CREATE TRIGGER IF NOT EXISTS revise_deletes AFTER DELETE ON matches WHEN OLD.home_goals IS NOT NULL
    BEGIN UPDATE model_revision SET rev=rev+1 WHERE id=1; END;
