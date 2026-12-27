-- Tomorrow's schedule by technician
SELECT t.name AS technician, s.slot, c.name AS customer, v.appliance, v.status AS visit_status
FROM schedule s
JOIN technicians t ON t.id = s.technician_id
JOIN visits v      ON v.id = s.visit_id
JOIN customers c   ON c.id = v.customer_id
WHERE s.visit_date = CURRENT_DATE + 1
  AND s.status = 'booked'
ORDER BY t.id, array_position(ARRAY['9-11', '11-1', '2-4', '4-6'], s.slot);
