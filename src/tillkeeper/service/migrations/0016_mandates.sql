-- Which signed mandates were used for which payment. A mandate can have a budget of its own.
CREATE TABLE mandate_uses (
    owner text NOT NULL REFERENCES owners,
    fingerprint text NOT NULL,
    decision_id text NOT NULL REFERENCES decisions,
    amount numeric NOT NULL, -- In the currency of the mandate.
    used_at timestamptz NOT NULL,
    PRIMARY KEY (owner, fingerprint, decision_id)
);
