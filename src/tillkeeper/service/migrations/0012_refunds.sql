-- Where we looked for money that a seller sent back. One transfer counts for one payment only.
CREATE TABLE refunds (
    decision_id text PRIMARY KEY REFERENCES decisions,
    transfer text UNIQUE, -- Empty if the blockchain does not show it.
    looked_at timestamptz NOT NULL,
    tries int NOT NULL
);
CREATE INDEX decisions_said_refunded ON decisions (decided_at) WHERE reported = 'refunded';
