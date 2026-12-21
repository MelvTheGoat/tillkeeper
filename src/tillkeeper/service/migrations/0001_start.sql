-- Owners and the people who may log in for them.
CREATE TABLE owners (
    owner text PRIMARY KEY,
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE people (
    owner text NOT NULL REFERENCES owners,
    name text NOT NULL,
    password_hash text NOT NULL,
    PRIMARY KEY (owner, name)
);

CREATE TABLE sessions (
    session_id text PRIMARY KEY,
    secret_hash bytea NOT NULL,
    owner text NOT NULL,
    name text NOT NULL,
    expires_at timestamptz NOT NULL,
    FOREIGN KEY (owner, name) REFERENCES people
);

-- Keys for agents. Only a hash is kept.
CREATE TABLE agent_keys (
    key_id text PRIMARY KEY,
    secret_hash bytea NOT NULL,
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    revoked_at timestamptz
);

-- Every version of a policy is kept. The highest version is the one in force.
CREATE TABLE policies (
    owner text NOT NULL REFERENCES owners,
    version int NOT NULL,
    text text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, version)
);

CREATE TABLE stops (
    owner text NOT NULL REFERENCES owners,
    kind text NOT NULL CHECK (kind IN ('all', 'agent', 'payee')),
    target text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (owner, kind, target)
);

-- One row per check. A held payment changes once, when a person answers or time runs out.
CREATE TABLE decisions (
    decision_id text PRIMARY KEY,
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    retry_key text NOT NULL,
    request_hash bytea NOT NULL,
    request jsonb NOT NULL, -- Secrets and personal data are hidden.
    resource_hash text NOT NULL,
    answer jsonb NOT NULL,
    verdict text NOT NULL CHECK (verdict IN ('allow', 'hold', 'block')),
    decided_at timestamptz NOT NULL,
    answer_by timestamptz,
    CHECK ((verdict = 'hold') = (answer_by IS NOT NULL)),
    UNIQUE (owner, agent, retry_key)
);
CREATE INDEX decisions_waiting ON decisions (owner, answer_by) WHERE verdict = 'hold';

-- Money set aside or spent.
--   held:     may still be paid. It always counts, however old it is.
--   spent:    counts while spent_at is inside a window.
--   released: can never be paid, so it does not count.
CREATE TABLE ledger (
    decision_id text PRIMARY KEY REFERENCES decisions,
    owner text NOT NULL,
    family text[] NOT NULL,
    amount numeric(38, 18) NOT NULL CHECK (amount > 0),
    state text NOT NULL CHECK (state IN ('held', 'spent', 'released')),
    token_id text NOT NULL UNIQUE,
    token_issued_at timestamptz NOT NULL,
    token_expires_at timestamptz NOT NULL,
    settle_by timestamptz NOT NULL,
    spent_at timestamptz,
    next_look_at timestamptz NOT NULL, -- When the worker should next try to settle this.
    CHECK ((state = 'spent') = (spent_at IS NOT NULL)),
    CHECK (settle_by >= token_expires_at)
);
CREATE INDEX ledger_held ON ledger (owner) INCLUDE (amount, family) WHERE state = 'held';
CREATE INDEX ledger_spent ON ledger (owner, spent_at) INCLUDE (amount, family)
    WHERE state = 'spent';
CREATE INDEX ledger_to_settle ON ledger (next_look_at) WHERE state = 'held';

-- The log of everything that happened. Rows can be added, never changed or removed.
CREATE TABLE events (
    event_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    at timestamptz NOT NULL,
    owner text NOT NULL,
    kind text NOT NULL,
    actor text NOT NULL,
    decision_id text,
    data jsonb NOT NULL
);
CREATE INDEX events_by_owner ON events (owner, event_id);
CREATE INDEX events_by_decision ON events (decision_id) WHERE decision_id IS NOT NULL;

CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'the event log can only be added to';
END $$;
CREATE TRIGGER events_add_only BEFORE UPDATE OR DELETE ON events
    FOR EACH ROW EXECUTE FUNCTION refuse_change();
CREATE TRIGGER events_no_truncate BEFORE TRUNCATE ON events
    FOR EACH STATEMENT EXECUTE FUNCTION refuse_change();
