-- Rebuilds all six tables from scratch (mock data only).
DROP TABLE IF EXISTS schedule, call_responses, waiting_list, visits, technicians, customers;

CREATE TABLE customers (
    id           SERIAL PRIMARY KEY,
    name         TEXT NOT NULL,
    phone        TEXT NOT NULL UNIQUE,
    language     TEXT NOT NULL CHECK (language IN ('en', 'hi')),
    address      TEXT NOT NULL,
    do_not_call  BOOLEAN NOT NULL DEFAULT FALSE
);

CREATE TABLE technicians (
    id    SERIAL PRIMARY KEY,
    name  TEXT NOT NULL
);

-- The repair job. Its date, slot and technician are in "schedule".
CREATE TABLE visits (
    id           SERIAL PRIMARY KEY,
    customer_id  INT NOT NULL REFERENCES customers(id),
    appliance    TEXT NOT NULL,
    problem      TEXT,
    landmark     TEXT,
    is_urgent    BOOLEAN NOT NULL DEFAULT FALSE,
    status       TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending', 'confirmed', 'unconfirmed', 'cancelled', 'rescheduled', 'needs_human')),
    human_reason     TEXT,  -- why a call ended with a human
    human_choice     TEXT CHECK (human_choice IN ('keep', 'free', 'callback')),  -- what the human decided
    decision         TEXT CHECK (decision IN ('keep', 'free', 'human')),  -- set by the decision agent
    decision_reason  TEXT
);

CREATE TABLE waiting_list (
    id              SERIAL PRIMARY KEY,
    customer_id     INT NOT NULL REFERENCES customers(id),
    appliance       TEXT NOT NULL,
    problem         TEXT,
    preferred_slot  TEXT CHECK (preferred_slot IN ('9-11', '11-1', '2-4', '4-6')),  -- NULL = any slot
    status          TEXT NOT NULL DEFAULT 'waiting' CHECK (status IN ('waiting', 'scheduled')),
    added_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    visit_id        INT UNIQUE REFERENCES visits(id),  -- the visit created for them, once scheduled
    decision_reason TEXT
);

-- One row for every reply, including wrong keys and unanswered calls.
CREATE TABLE call_responses (
    id             SERIAL PRIMARY KEY,
    visit_id       INT NOT NULL REFERENCES visits(id),
    attempt        INT NOT NULL DEFAULT 1,
    response_type  TEXT NOT NULL
                   CHECK (response_type IN ('confirm', 'cancel', 'reschedule', 'wrong_key', 'no_answer', 'free_text')),
    raw_input      TEXT,  -- what the customer pressed or said; NULL for no answer
    created_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE schedule (
    id             SERIAL PRIMARY KEY,
    technician_id  INT  NOT NULL REFERENCES technicians(id),
    visit_id       INT  NOT NULL REFERENCES visits(id),
    visit_date     DATE NOT NULL,
    slot           TEXT NOT NULL CHECK (slot IN ('9-11', '11-1', '2-4', '4-6')),
    status         TEXT NOT NULL DEFAULT 'booked' CHECK (status IN ('booked', 'cancelled')),
    reason         TEXT
);

-- A technician can have only one BOOKED visit per date and slot.
-- Cancelled rows are ignored, so a freed slot can be used again.
CREATE UNIQUE INDEX one_booking_per_technician_slot
    ON schedule (technician_id, visit_date, slot)
    WHERE status = 'booked';

-- A visit can be booked in only one place at a time.
CREATE UNIQUE INDEX one_booking_per_visit
    ON schedule (visit_id)
    WHERE status = 'booked';
