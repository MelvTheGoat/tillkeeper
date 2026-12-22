-- Finds a retry. It starts with the key, because that alone leaves one row.
CREATE UNIQUE INDEX decisions_retry ON decisions (retry_key, agent, owner);
ALTER TABLE decisions DROP CONSTRAINT decisions_owner_agent_retry_key_key;

-- Each check reads and writes this long text. LZ4 packs it several times faster.
ALTER TABLE agent_memory ALTER COLUMN memory SET COMPRESSION lz4;
