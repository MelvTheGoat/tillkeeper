-- A daily limit for payees that no person has approved. See `new_payees_per_day` in the policy.
ALTER TABLE questions DROP CONSTRAINT questions_covers_check;
ALTER TABLE questions ADD CHECK (covers IN ('payment', 'payee', 'agent', 'new_payee'));
CREATE INDEX questions_about_new_payees ON questions (owner, payee) WHERE covers = 'new_payee';

-- The payee was new when the money was set aside, so it counts towards that limit.
ALTER TABLE ledger ADD COLUMN new_payee boolean NOT NULL DEFAULT false;
CREATE INDEX ledger_new_payees ON ledger (owner, spent_at) WHERE new_payee AND state <> 'released';
