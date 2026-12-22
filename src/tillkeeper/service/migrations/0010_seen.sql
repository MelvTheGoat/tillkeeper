-- The numbers that the risk model saw for each payment. A later model learns from exactly these, and
-- can be compared with the old one on them. They hold no names, no addresses and no text.
CREATE TABLE seen (
    decision_id text PRIMARY KEY REFERENCES decisions,
    at timestamptz NOT NULL,
    features text NOT NULL, -- A fingerprint of the list of numbers, which can change with a release.
    numbers bytea NOT NULL, -- With what the agent says, and then without it.
    amount double precision NOT NULL, -- In the owner's currency.
    could_lose double precision NOT NULL, -- What the agent could still spend in 24 hours.
    model text NOT NULL,
    chance double precision NOT NULL
);
CREATE INDEX seen_by_time ON seen (at);
