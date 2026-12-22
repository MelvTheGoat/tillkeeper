-- Addresses that want to hear when something needs a person. The key for the signatures is worked
-- out from the installation's own key, so it is not in here.
CREATE TABLE webhooks (
    webhook_id text PRIMARY KEY,
    owner text NOT NULL REFERENCES owners,
    url text NOT NULL,
    created_by text NOT NULL,
    created_at timestamptz NOT NULL,
    removed_at timestamptz,
    last_problem text -- Why the last try failed. Empty after a success.
);
CREATE INDEX webhooks_by_owner ON webhooks (owner) WHERE removed_at IS NULL;

-- Messages to send. They are written in the same step as the change that they tell about.
CREATE TABLE webhook_messages (
    message_id text NOT NULL,
    webhook_id text NOT NULL REFERENCES webhooks,
    body text NOT NULL,
    at timestamptz NOT NULL,
    tries int NOT NULL DEFAULT 0,
    next_try_at timestamptz, -- Empty once it was delivered or given up.
    delivered_at timestamptz,
    PRIMARY KEY (message_id, webhook_id)
);
CREATE INDEX webhook_messages_to_send ON webhook_messages (next_try_at)
    WHERE next_try_at IS NOT NULL;
CREATE INDEX webhook_messages_by_time ON webhook_messages (at);
