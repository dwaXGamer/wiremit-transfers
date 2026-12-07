-- schema.sql: Wiremit transfers service (PostgreSQL 16)

CREATE TABLE customers (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    full_name   TEXT        NOT NULL CHECK (length(trim(full_name)) > 0),
    email       TEXT        NOT NULL,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

-- emails are unique regardless of case (Dwayne@ and dwayne@ are one person)
CREATE UNIQUE INDEX customers_email_lower_uq ON customers (lower(email));

CREATE TABLE recipients (
    id           BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id  BIGINT      NOT NULL REFERENCES customers (id) ON DELETE RESTRICT,
    full_name    TEXT        NOT NULL CHECK (length(trim(full_name)) > 0),
    phone        TEXT,
    created_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    -- lets transfers point at a (recipient, customer) pair, see below
    CONSTRAINT recipients_id_customer_uq UNIQUE (id, customer_id)
);

CREATE INDEX idx_recipients_customer ON recipients (customer_id);

CREATE TABLE transfers (
    id            BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    customer_id   BIGINT        NOT NULL,
    recipient_id  BIGINT        NOT NULL,
    amount        NUMERIC(12,2) NOT NULL,
    fee           NUMERIC(12,2) NOT NULL,
    total         NUMERIC(12,2) NOT NULL,
    status        TEXT          NOT NULL DEFAULT 'PENDING',
    created_at    TIMESTAMPTZ   NOT NULL DEFAULT now(),

    CONSTRAINT transfers_customer_fk
        FOREIGN KEY (customer_id) REFERENCES customers (id) ON DELETE RESTRICT,
    -- the database itself guarantees the recipient belongs to this customer
    CONSTRAINT transfers_recipient_belongs_to_customer_fk
        FOREIGN KEY (recipient_id, customer_id)
        REFERENCES recipients (id, customer_id) ON DELETE RESTRICT,
    CONSTRAINT transfers_amount_range_ck  CHECK (amount BETWEEN 10 AND 1000),
    CONSTRAINT transfers_fee_minimum_ck   CHECK (fee >= 2),
    CONSTRAINT transfers_total_ck         CHECK (total = amount + fee),
    CONSTRAINT transfers_status_ck
        CHECK (status IN ('PENDING', 'PAID', 'FAILED', 'CANCELLED'))
);

-- GET /customers/{id}/transfers lists newest first
CREATE INDEX idx_transfers_customer_created ON transfers (customer_id, created_at DESC);
-- query (a): only PENDING rows go in this index, so it stays small
CREATE INDEX idx_transfers_pending_created ON transfers (created_at) WHERE status = 'PENDING';
