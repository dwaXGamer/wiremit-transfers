-- seed.sql: sample data. No real customer data: every email is on example.com, a domain reserved for examples.
-- Dates are relative to now(), so the reporting queries return rows on any day.

INSERT INTO customers (full_name, email, created_at) VALUES
    ('Dwayne Mhlanga', 'dwayne.mhlanga@example.com', now() - interval '120 days'),  -- id 1
    ('Rumbi Reed',     'rumbi.reed@example.com',     now() - interval '90 days'),   -- id 2
    ('Calvin West',    'calvin.west@example.com',    now() - interval '60 days'),   -- id 3
    ('Nyasha Ncube',   'nyasha.ncube@example.com',   now() - interval '5 days');    -- id 4, never sends

INSERT INTO recipients (customer_id, full_name, phone) VALUES
    (1, 'Chipo Moyo',     '+263771000001'),  -- id 1
    (1, 'Tatenda Sibanda','+263772000002'),  -- id 2
    (2, 'Kudzai Ncube',   '+263773000003'),  -- id 3
    (3, 'Simba Chikomo',  '+263774000004'),  -- id 4
    (3, 'Ruvimbo Zhou',   '+263775000005');  -- id 5

-- Fee and total are worked out from the amount here (3%, minimum 2.00,
-- rounded half up to cents), so the sample rows can never disagree with the rule.
INSERT INTO transfers (customer_id, recipient_id, amount, fee, total, status, created_at)
SELECT customer_id, recipient_id, amount,
       greatest(round(amount * 0.03, 2), 2.00)          AS fee,
       amount + greatest(round(amount * 0.03, 2), 2.00) AS total,
       status, created_at
FROM (VALUES
    -- this month
    (1, 1,  100.00, 'PENDING',   now() - interval '3 hours'),    -- query (a)
    (1, 2,   66.67, 'PENDING',   now() - interval '90 minutes'), -- query (a)
    (1, 1,   50.00, 'PENDING',   now() - interval '10 minutes'), -- too recent for (a)
    (2, 3, 1000.00, 'PAID',      now() - interval '2 hours'),
    (2, 3,  250.50, 'PAID',      now() - interval '4 hours'),
    (3, 4,   10.00, 'PAID',      now() - interval '5 hours'),
    (3, 5,  500.00, 'FAILED',    now() - interval '6 hours'),
    (1, 2,  300.00, 'CANCELLED', now() - interval '7 hours'),
    -- older, outside this month
    (2, 3,  400.00, 'PAID',      now() - interval '45 days'),
    (3, 4,  120.00, 'PAID',      now() - interval '60 days'),
    (1, 1,  200.00, 'PAID',      now() - interval '75 days')
) AS t (customer_id, recipient_id, amount, status, created_at);
