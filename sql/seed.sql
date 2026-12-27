-- Mock data. All names and phone numbers are made up.
-- IDs start at 1 because schema.sql has just rebuilt the tables.
INSERT INTO technicians (name) VALUES ('Ravi'), ('Sunita'), ('Imran');

-- Customers 1-10 have visits tomorrow. Customers 11-14 are waiting.
INSERT INTO customers (name, phone, language, address) VALUES
    ('Aarav Sharma',  '+91-00000-00001', 'hi', '12 Gandhi Road'),
    ('Priya Nair',    '+91-00000-00002', 'en', '4 Lake View Apartments'),
    ('Rohan Gupta',   '+91-00000-00003', 'hi', '88 Station Road'),
    ('Meera Iyer',    '+91-00000-00004', 'en', '21 Temple Street'),
    ('Kabir Khan',    '+91-00000-00005', 'hi', '7 Nehru Nagar'),
    ('Ananya Das',    '+91-00000-00006', 'en', '53 Park Lane'),
    ('Vikram Singh',  '+91-00000-00007', 'hi', '19 Civil Lines'),
    ('Fatima Ali',    '+91-00000-00008', 'en', '30 Rose Garden'),
    ('Suresh Patel',  '+91-00000-00009', 'hi', '65 Market Road'),
    ('Neha Verma',    '+91-00000-00010', 'en', '2 Hill Colony'),
    ('Arjun Reddy',   '+91-00000-00011', 'en', '41 River Road'),
    ('Pooja Mishra',  '+91-00000-00012', 'hi', '9 Shanti Nagar'),
    ('Daniel Thomas', '+91-00000-00013', 'en', '77 Church Street'),
    ('Kavita Joshi',  '+91-00000-00014', 'hi', '15 Subhash Marg');

INSERT INTO visits (customer_id, appliance) VALUES
    (1, 'Washing machine'), (2, 'Refrigerator'), (3, 'Air conditioner'),
    (4, 'Microwave'), (5, 'Water purifier'), (6, 'Washing machine'),
    (7, 'Geyser'), (8, 'Refrigerator'), (9, 'Television'), (10, 'Dishwasher');

-- 10 of tomorrow's 12 places. 9-11 and 11-1 are full.
-- Free: Imran 2-4 and Imran 4-6.
INSERT INTO schedule (technician_id, visit_id, visit_date, slot, reason)
SELECT technician_id, visit_id, CURRENT_DATE + 1, slot, 'Original booking'
FROM (VALUES
    (1, 1, '9-11'), (2, 2, '9-11'), (3, 3, '9-11'),
    (1, 4, '11-1'), (2, 5, '11-1'), (3, 6, '11-1'),
    (1, 7, '2-4'),  (2, 8, '2-4'),
    (1, 9, '4-6'),  (2, 10, '4-6')
) AS booking (technician_id, visit_id, slot);

-- Different times, so "who waited longest" has a clear answer.
INSERT INTO waiting_list (customer_id, appliance, problem, preferred_slot, added_at) VALUES
    (11, 'Refrigerator',    'Not cooling',       '9-11', now() - INTERVAL '4 days'),
    (12, 'Washing machine', 'Not draining',      '2-4',  now() - INTERVAL '3 days'),
    (13, 'Air conditioner', 'Water leaking',     NULL,   now() - INTERVAL '2 days'),
    (14, 'Geyser',          'Water not heating', '4-6',  now() - INTERVAL '1 day');
