-- What the risk model remembers about each agent. It is updated in the same step as the budget.
CREATE TABLE agent_memory (
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    -- JSON. Only our own code reads it, so the database need not. It changes with every payment,
    -- so it needs a fast compression.
    memory text COMPRESSION lz4 NOT NULL,
    PRIMARY KEY (owner, agent)
) WITH (fillfactor = 70);

-- Who paid whom, as counts. Other owners only ever see how many there are.
CREATE TABLE paid_payees (
    payee text NOT NULL,
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    payments bigint NOT NULL,
    PRIMARY KEY (payee, owner, agent)
);

-- The last price that each owner paid. The offer is a fingerprint, not a web address.
CREATE TABLE paid_prices (
    offer text NOT NULL,
    owner text NOT NULL REFERENCES owners,
    usd double precision NOT NULL,
    PRIMARY KEY (offer, owner)
);

-- Where the request came from, as a fingerprint. Kept for payments that wait for a person.
ALTER TABLE decisions ADD COLUMN place text;
