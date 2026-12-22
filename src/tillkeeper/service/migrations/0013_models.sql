-- Risk models that were trained later than the one that comes with this release.
CREATE TABLE models (
    version text PRIMARY KEY,
    file text COMPRESSION lz4 NOT NULL,
    made_at timestamptz NOT NULL,
    report jsonb NOT NULL, -- What it learned from, and how it did in each test before it got here.
    state text NOT NULL CHECK (state IN ('silent', 'live', 'retired', 'refused'))
);

-- Which model decides. The last row counts. Without a version, it is the one from this release.
CREATE TABLE model_changes (
    change_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL,
    version text REFERENCES models,
    replaced text REFERENCES models, -- The one that decided before.
    actor text NOT NULL,
    why text NOT NULL
);

-- What a silent model would have said about real payments, next to the live one. Both answers are
-- worked out in the same way from the chance of a loss, without questions that were asked before.
CREATE TABLE silent_answers (
    version text NOT NULL REFERENCES models,
    decision_id text NOT NULL REFERENCES decisions,
    chance double precision NOT NULL,
    answer text NOT NULL,
    live_chance double precision NOT NULL,
    live_answer text NOT NULL,
    PRIMARY KEY (version, decision_id)
);
