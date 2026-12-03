-- Память по серийному номеру: год выпуска с шильды из прошлых заявок по этой же машине
-- $1 — серийный номер текущей заявки, $2 — ID текущей заявки (её саму не берём)
WITH s AS (
  SELECT upper(regexp_replace(coalesce($1::text, ''), '[^A-Za-z0-9]', '', 'g')) AS sn
)
SELECT r.item_id,
       to_char(r.created_at, 'DD.MM.YYYY') AS run_date,
       r.plate::jsonb ->> 'year'  AS year,
       r.plate::jsonb ->> 'model' AS plate_model
FROM agent_runs r, s
WHERE length(s.sn) >= 5
  AND r.plate IS NOT NULL
  AND (r.plate::jsonb ->> 'readable') = 'true'
  AND (r.plate::jsonb ->> 'year') ~ '^[0-9]{4}$'
  AND r.item_id::text <> coalesce($2::text, '')
  AND (upper(regexp_replace(coalesce(r.plate::jsonb ->> 'serial', ''), '[^A-Za-z0-9]', '', 'g')) = s.sn
    OR upper(regexp_replace(coalesce(r.serial, ''), '[^A-Za-z0-9]', '', 'g')) = s.sn)
ORDER BY r.created_at DESC
LIMIT 20;
