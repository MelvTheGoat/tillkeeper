-- Finds the newest answers for an owner.
CREATE INDEX decisions_newest ON decisions (owner, decided_at);
