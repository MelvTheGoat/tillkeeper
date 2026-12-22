-- Things that the owner should look at. The subject keeps us from saying the same thing twice.
CREATE TABLE warnings (
    warning_id text PRIMARY KEY,
    owner text NOT NULL REFERENCES owners,
    kind text NOT NULL,
    subject text NOT NULL,
    agent text,
    text text NOT NULL,
    data jsonb NOT NULL,
    at timestamptz NOT NULL,
    UNIQUE (owner, kind, subject)
);
CREATE INDEX warnings_by_time ON warnings (owner, at);
