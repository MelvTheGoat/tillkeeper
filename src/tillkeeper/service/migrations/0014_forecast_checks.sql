-- Forecasts for one day, kept to see later how good they were.
CREATE TABLE forecast_checks (
    owner text NOT NULL REFERENCES owners,
    agent text NOT NULL,
    made_at timestamptz NOT NULL,
    currency text NOT NULL,
    low double precision NOT NULL,
    middle double precision NOT NULL,
    high double precision NOT NULL,
    spent double precision, -- Empty until the day is over.
    PRIMARY KEY (owner, agent, made_at)
);
CREATE INDEX forecast_checks_open ON forecast_checks (made_at) WHERE spent IS NULL;
