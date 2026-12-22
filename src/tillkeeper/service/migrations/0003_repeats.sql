-- What the agent last said about a payment. It can only make later answers stricter.
ALTER TABLE decisions ADD COLUMN reported text;
CREATE INDEX decisions_said_failed ON decisions (owner, agent, resource_hash, decided_at)
    WHERE reported = 'payment_failed';
