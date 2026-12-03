WITH p AS (
  SELECT (e->>'i')::int AS part_idx, e->>'rx' AS rx
  FROM json_array_elements($2::json) e
  WHERE coalesce(e->>'rx', '') <> ''
),
hits AS (
  SELECT DISTINCT p.part_idx, c.part_number, c.part_name, c.is_kit, c.serial_from, c.serial_to, m.filename,
         left(coalesce(c.remarks, ''), 300) AS remarks,
         c.source_type, c.pn_assumed, c.ocr_flags,
         upper(regexp_replace(coalesce(c.serial_from, c.serial_to, ''), '[^A-Za-z]', '', 'g')) AS sn_prefix,
         nullif(regexp_replace(coalesce(c.serial_from, ''), '\D', '', 'g'), '')::bigint AS sn_from,
         nullif(regexp_replace(coalesce(c.serial_to, ''), '\D', '', 'g'), '')::bigint AS sn_to
  FROM atlas_parts_models pm
  JOIN atlas_parts_catalog c ON c.id = pm.part_id
  JOIN manuals_inventory m ON m.id = c.source_file
  JOIN p ON c.part_name ~* p.rx
  WHERE $1 <> ''
    AND pm.model_normalized = $1
    AND c.part_number IS NOT NULL
),
cls AS (
  SELECT h.*,
         -- номер только из скана (старый каталог / дописан «00» / сомнительно прочитан) и не подтверждён другим источником
         ((coalesce(h.source_type, '') = 'ocr_old' OR coalesce(h.pn_assumed, false) OR coalesce(h.ocr_flags, '') <> '')
          AND NOT EXISTS (SELECT 1 FROM atlas_parts_catalog x
                          WHERE x.part_number = h.part_number
                            AND NOT (coalesce(x.source_type, '') = 'ocr_old' OR coalesce(x.pn_assumed, false) OR coalesce(x.ocr_flags, '') <> ''))) AS ocr_weak,
         (h.sn_prefix = $3 AND $4::bigint > 0 AND (h.sn_from IS NOT NULL OR h.sn_to IS NOT NULL)) AS has_range,
         (h.sn_prefix = $3 AND $4::bigint > 0 AND (h.sn_from IS NOT NULL OR h.sn_to IS NOT NULL)
          AND (h.sn_from IS NULL OR h.sn_from <= $4::bigint)
          AND (h.sn_to IS NULL OR $4::bigint <= h.sn_to)) AS in_range
  FROM hits h
),
best AS (
  SELECT part_idx, filename, max(coalesce(sn_from, 0)) AS best_sn
  FROM cls WHERE in_range GROUP BY part_idx, filename
),
wet AS (
  SELECT DISTINCT x.part_number FROM atlas_parts_catalog x
  WHERE x.part_number IN (SELECT part_number FROM hits)
    AND x.part_name ~* '(liquid|water|condens|moisture|\mWSD\M)'
),
ranked AS (
  SELECT k.part_idx, k.part_number, k.part_name, k.is_kit, k.serial_from, k.serial_to, k.filename, k.remarks,
         k.source_type, k.pn_assumed, k.ocr_flags, k.ocr_weak,
         CASE WHEN k.in_range AND coalesce(k.sn_from, 0) = b.best_sn THEN 'serial'
              WHEN k.has_range AND NOT k.in_range THEN 'out'
              ELSE 'model' END AS match_quality,
         (w.part_number IS NOT NULL) AS wet,
         row_number() OVER (PARTITION BY k.part_idx
                            ORDER BY (k.in_range AND coalesce(k.sn_from, 0) = b.best_sn) DESC,
                                     (k.has_range AND NOT k.in_range), k.ocr_weak, k.is_kit, k.part_number) AS rn
  FROM cls k
  LEFT JOIN best b ON b.part_idx = k.part_idx AND b.filename = k.filename
  LEFT JOIN wet w ON w.part_number = k.part_number
)
SELECT part_idx, part_number, part_name, is_kit, serial_from, serial_to, filename, remarks, match_quality, wet,
       source_type, pn_assumed, ocr_flags, ocr_weak
FROM ranked
WHERE rn <= 150
ORDER BY part_idx, rn;
