-- Wallet addresses on the US sanctions list. The worker replaces them when the list changes.
CREATE TABLE sanctioned (
    address text PRIMARY KEY
);

-- One row: which list is loaded, and when we last made sure that it is the newest.
CREATE TABLE sanctions_list (
    only_row boolean PRIMARY KEY DEFAULT true CHECK (only_row),
    published date NOT NULL,
    version text NOT NULL,
    checked_at timestamptz NOT NULL
);
