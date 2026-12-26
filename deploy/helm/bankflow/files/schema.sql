CREATE TABLE IF NOT EXISTS accounts (
    id integer PRIMARY KEY, name text NOT NULL,
    balance bigint NOT NULL CHECK(balance >= 0)
);
CREATE TABLE IF NOT EXISTS transfers (
    id uuid PRIMARY KEY, src integer NOT NULL REFERENCES accounts,
    dst integer NOT NULL REFERENCES accounts, CHECK(src <> dst),
    amount bigint NOT NULL CHECK(amount BETWEEN 1 AND 100000000),
    memo varchar(80) NOT NULL, maker text NOT NULL, created timestamptz NOT NULL,
    status text NOT NULL CHECK(status IN ('PENDING','POSTED','REJECTED'))
);
CREATE TABLE IF NOT EXISTS events (
    seq bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    transfer uuid NOT NULL REFERENCES transfers, actor text NOT NULL,
    action text NOT NULL CHECK(action IN ('SUBMITTED','POSTED','REJECTED')),
    occurred timestamptz NOT NULL, UNIQUE(transfer,action)
);
INSERT INTO accounts VALUES (4101,'Operations',32500000),(4102,'Payroll',18450000),(4103,'Reserve',90000000)
ON CONFLICT DO NOTHING;
WITH seed AS (
    INSERT INTO transfers(id,src,dst,amount,memo,maker,created,status) VALUES
    ('2742de15-3e1a-4779-99db-e89443dbe601',4101,4102,4250000,'Payroll top-up','maya',now()-interval '15 minutes','PENDING'),
    ('bbdefa96-5e17-44c0-89a9-9d4d283feb3a',4103,4101,12000000,'Quarterly allocation','maya',now()-interval '1 hour','PENDING')
    ON CONFLICT DO NOTHING RETURNING id,maker,created
)
INSERT INTO events(transfer,actor,action,occurred) SELECT id,maker,'SUBMITTED',created FROM seed;

-- Additive changes for imported Phase 2 databases. No changes to account balances.
ALTER TABLE transfers ADD COLUMN IF NOT EXISTS rapid boolean NOT NULL DEFAULT false;
ALTER TABLE transfers ADD COLUMN IF NOT EXISTS review_note varchar(240);
CREATE INDEX IF NOT EXISTS by_source_time ON transfers (src,created);
CREATE INDEX IF NOT EXISTS posted_time ON events (occurred,transfer) WHERE action='POSTED';
