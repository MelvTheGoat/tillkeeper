-- What a person was asked. One question can cover many payments, and the answer counts for a while.
CREATE TABLE questions (
    question_id text PRIMARY KEY,
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    covers text NOT NULL CHECK (covers IN ('payment', 'payee', 'agent')),
    payee text NOT NULL,
    amount double precision NOT NULL, -- In the owner's currency. A yes does not cover more.
    chance double precision NOT NULL,
    state text NOT NULL CHECK (state IN ('open', 'approved', 'refused', 'unanswered')),
    opened_at timestamptz NOT NULL,
    answered_by text,
    until timestamptz NOT NULL -- When an open question closes, or an answer stops counting.
);
CREATE INDEX questions_that_count ON questions (owner, agent, until)
    WHERE covers <> 'payment' AND state <> 'unanswered';

ALTER TABLE decisions ADD COLUMN question_id text REFERENCES questions;
CREATE INDEX decisions_by_question ON decisions (question_id) WHERE verdict = 'hold';

-- Payments that are already waiting get a question of their own.
INSERT INTO questions
    SELECT 'que_' || substr(decision_id, 5), owner, agent, 'payment', request ->> 'payee', 0, 0,
           'open', decided_at, NULL, answer_by
    FROM decisions WHERE verdict = 'hold';
UPDATE decisions SET question_id = 'que_' || substr(decision_id, 5) WHERE verdict = 'hold';
ALTER TABLE decisions ADD CHECK (verdict <> 'hold' OR question_id IS NOT NULL);
