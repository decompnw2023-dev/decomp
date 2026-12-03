WITH p AS (
  SELECT (e->>'i')::int AS part_idx,
         coalesce(e->>'hrx', '') AS hrx,
         coalesce(ARRAY(SELECT json_array_elements_text(e->'pns')), '{}'::text[]) AS pns
  FROM json_array_elements($4::json) e
)
SELECT * FROM (
  SELECT p.part_idx, 'history' AS src, q.part_number, q.part_number_norm, q.part_name, q.category,
         q.price, q.currency, q.supplier, q.quote_date, q.task_subject, q.model_hint, q.serial_hint,
         CASE
           WHEN cardinality(p.pns) > 0 AND q.part_number_norm = ANY(p.pns) THEN 'pn'
           WHEN $1 <> '' AND q.serial_hint = $1 THEN 'serial'
           WHEN $2 <> '' AND q.model_norm = $2 THEN 'model'
           WHEN $3 <> '' AND regexp_replace(coalesce(q.model_hint, ''), '[^A-Z0-9А-ЯЁ]', '', 'g') = $3 THEN 'model'
         END AS match_kind,
         (p.hrx <> '' AND (coalesce(q.part_name, '') || ' ' || coalesce(q.source_line, '')) ~* p.hrx) AS type_match,
         NULL::boolean AS ocr_weak
  FROM quote_history q CROSS JOIN p
  WHERE q.usable
) h
WHERE h.match_kind IS NOT NULL
UNION ALL
SELECT * FROM (
  SELECT DISTINCT p.part_idx, 'catalog_pn' AS src, c.part_number,
         regexp_replace(c.part_number, '\s', '', 'g') AS part_number_norm,
         c.part_name, NULL::text AS category, NULL::numeric AS price, NULL::text AS currency,
         NULL::text AS supplier, NULL::date AS quote_date, m.filename AS task_subject,
         pm.model_normalized AS model_hint, c.serial_from AS serial_hint,
         'pn' AS match_kind, true AS type_match,
         ((coalesce(c.source_type, '') = 'ocr_old' OR coalesce(c.pn_assumed, false) OR coalesce(c.ocr_flags, '') <> '')
          AND NOT EXISTS (SELECT 1 FROM atlas_parts_catalog x
                          WHERE x.part_number = c.part_number
                            AND NOT (coalesce(x.source_type, '') = 'ocr_old' OR coalesce(x.pn_assumed, false) OR coalesce(x.ocr_flags, '') <> ''))) AS ocr_weak
  FROM p
  JOIN atlas_parts_catalog c ON regexp_replace(c.part_number, '\s', '', 'g') = ANY(p.pns)
  JOIN atlas_parts_models pm ON pm.part_id = c.id
  JOIN manuals_inventory m ON m.id = c.source_file
  WHERE cardinality(p.pns) > 0
  LIMIT 200
) c;
