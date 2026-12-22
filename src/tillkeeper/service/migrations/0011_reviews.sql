-- Payments that a person looks back at. Most are picked by chance from those that were paid.
CREATE TABLE reviews (
    decision_id text PRIMARY KEY REFERENCES decisions,
    owner text NOT NULL REFERENCES owners,
    picked_at timestamptz NOT NULL,
    chance double precision, -- How likely it was to be picked. Empty if a person chose it.
    fine boolean, -- Empty until a person answers.
    answered_by text,
    answered_at timestamptz,
    CHECK (chance > 0 AND chance <= 1)
);
CREATE INDEX reviews_open ON reviews (owner, picked_at) WHERE fine IS NULL;

-- The days for which payments were picked already.
CREATE TABLE review_days (
    owner text NOT NULL REFERENCES owners,
    day date NOT NULL,
    payments int NOT NULL,
    PRIMARY KEY (owner, day)
);
