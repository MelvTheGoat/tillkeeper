-- What the public blockchain shows about payees. Loaded from a file, see docs/forecast.md.
CREATE TABLE payee_facts (
    payee text PRIMARY KEY,
    first_seen timestamptz NOT NULL,
    buyers int NOT NULL CHECK (buyers >= 0),
    careful_buyers double precision NOT NULL CHECK (careful_buyers >= 0),
    buyers_per_day double precision NOT NULL,
    came_back_share double precision NOT NULL,
    same_price_share double precision NOT NULL,
    until timestamptz NOT NULL -- The end of the time that these facts cover.
);
