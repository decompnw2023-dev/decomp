"""Post-processing of atlas_parts_catalog (run after atlas_extract_parts.py).

0. part_number: filled from a 10-digit number in part_name when empty
   ("OIL FILTER (PACKED 1635686700)" -> "1635 6867 00").
1. is_kit: true exactly for rows whose part_name contains the word "kit" or whose
   part_number starts with "29". Demoted rows that are bullet items ("part of
   assembly above") directly under a kit row on the same PDF page get
   "component of kit <kit part_number>" appended to remarks.
2. atlas_parts_models: one row per (part, normalized model), parsed from model.
   Rows whose model is only a folder / file-name fallback are left out.
"""
import os
import re

import psycopg2
from psycopg2.extras import execute_values

KIT_RULE = r"(part_name ~* '\mkits?\M' OR part_number LIKE '29%')"

TOKEN = re.compile(
    r'(?:\bGA\s?|(?<=[,\s])-\s?)(\d{2,3})(\+|[CL](?![a-z]))?'
    r'(?:\s?(W)(?=\b|\s?VSD))?(?:\s?(VSD(?:\+|s(?![a-z]))?))?')


def normalize(model):
    """'GA37, GA45, GA50, GA55 VSD GA50W, GA55W VSD' -> ['GA 37 VSD', ..., 'GA 55 W VSD']"""
    s = re.sub(r'[A-Z]{3}\s?-?\s?\d{3}\s?\d{3}', ' ', model)  # serial numbers
    s = re.sub(r'\s+and\s+', ', ', s)
    # groups: a new group starts where "GA" follows whitespace instead of a comma
    groups = re.split(r'(?<=[^,\s])\s+(?=GA\s?\d)', s)
    out = []
    for g in groups:
        toks = [list(m.groups()) for m in TOKEN.finditer(g)]
        if not toks:
            continue
        # "GA37, GA45, GA50, GA55 VSD": a trailing VSD applies to the whole group
        if len(toks) > 1 and toks[-1][3] and not any(t[3] for t in toks[:-1]):
            for t in toks[:-1]:
                t[3] = toks[-1][3]
        for num, mod, w, vsd in toks:
            name = f'GA {num}{mod or ""}' + (' W' if w else '') + (f' {vsd}' if vsd else '')
            if name not in out:
                out.append(name)
    return out


# row-level models at the start of remarks: "GA 55+ 400V/50Hz", "GA37(W)-8bar(e), GA45(W)-13bar(e)",
# "GA 37+ (A/W) IEC 200V", "GA 55, GA 75 - Roto-Xtend Duty Fluid"
REMARK_TOK = re.compile(
    r'\s*(?:,|and)?\s*(?:MAS )?GA ?(\d{2,3})(\s?\+|[CL](?![a-z]))?\s?(VSD\+?)?\s?(\((?:A/W|A|W)\)|W\b)?'
    r'\s?(VSD\+?)?(?:\s?-?\s?[\d.]+\s?(?:bar\(e\)|bar\b|psi\b))?')
# applicability codes of 2016+ parts lists: MODEL:GA55P_12, MODEL:GA45VP_15, MODEL:GA45PM_17W
MODEL_CODE = re.compile(r'MODEL:GA(\d{2,3})(VP|VSD|PM|P|V)?_\d+')
CODE_SUFFIX = {None: ('', None), 'P': ('+', None), 'VP': ('', 'VSD+'), 'VSD': ('', 'VSD'),
               'V': ('', 'VSD'), 'PM': ('', 'VSD')}  # PM = iPM, a VSD version
# 2018+ parts lists (GA90-160 2018 generation): MODEL:GA110A3, MODEL:GA90PA3, MODEL:GA132VSDW4.
# A3 / W4 = code set of the Antwerp / Wuxi edition (cooling is a separate COOL: code); VSD = VSD+.
MODEL_CODE_2018 = re.compile(r'MODEL:GA(\d{2,3})(P)?(VSD)?(?:A3|W4)\b')


def _name(num, mod, w, vsd):
    return f'GA {num}{mod or ""}' + (' W' if w else '') + (f' {vsd}' if vsd else '')


def row_models(remarks):
    """Models stated in the row itself: MODEL: codes first, else a leading model list."""
    codes = MODEL_CODE.findall(remarks)
    if codes:
        return 'code', [_name(num, CODE_SUFFIX[sfx or None][0], False, CODE_SUFFIX[sfx or None][1])
                        for num, sfx in codes]
    codes = MODEL_CODE_2018.findall(remarks)
    if codes:  # legend: GA110A3 = GA 110, GA90PA3 = GA 90 +, GA132VSDW4 = GA 132 VSD+
        return 'code', [_name(num, '+' if p else '', False, 'VSD+' if vsd else None)
                        for num, p, vsd in codes]
    out, pos = [], 0
    while True:
        m = REMARK_TOK.match(remarks, pos)
        if not m or m.end() == pos:
            break
        pos = m.end()
        num, mod, vsd1, w, vsd2 = m.groups()
        vsd, mod = vsd1 or vsd2, mod and mod.strip()
        if w == '(W)':          # "GA37(W)": air- and water-cooled versions
            out += [_name(num, mod, False, vsd), _name(num, mod, True, vsd)]
        else:                   # "(A)", "(A/W)" = cooling variants of the same model
            out.append(_name(num, mod, w == 'W', vsd))
    return 'remark', out


def _parts(name):
    m = re.match(r'GA (\d+)(\+|[CL])?( W)?(?: (VSD[+s]?))?$', name)
    return m.groups() if m else (name, None, None, None)


def resolve(cands, cover):
    """Map row-level models onto the document's cover models ("GA 37" in a VSD list -> "GA 37 VSD")."""
    out = []
    for c in cands:
        if c not in cover and ' W' in c and not any(' W' in m for m in cover):
            c = c.replace(' W', '')  # cover lists no water-cooled models separately
        if c in cover:
            hits = [c]
        else:
            num, mod, w, vsd = _parts(c)
            hits = [m for m in cover if _parts(m)[:3] == (num, mod, w) and (vsd is None or _parts(m)[3] == vsd)]
            if not hits and mod is None:  # code GA37VP_15 on a cover naming it "GA 37L VSD+"
                hits = [m for m in cover if _parts(m)[0] == num and _parts(m)[1] == 'L'
                        and _parts(m)[2:] == (w, vsd)]
            if not hits and mod is None:  # code GA90W4 on a cover naming only "GA 90+"
                hits = [m for m in cover if _parts(m)[0] == num and _parts(m)[1] == '+'
                        and _parts(m)[2:] == (w, vsd)]
            hits = hits or [c]  # not on the cover: trust the row itself
        out += [h for h in hits if h not in out]
    return out


def main():
    # Git: подключение из переменных .env (PG_*), было — чтение /opt/postgres/.env на старом сервере
    conn = psycopg2.connect(host=os.environ.get('PG_HOST', '127.0.0.1'), port=int(os.environ.get('PG_PORT', '5432')),
                            dbname=os.environ['PG_DB'], user=os.environ['PG_USER'],
                            password=os.environ['PG_PASSWORD'])
    cur = conn.cursor()
    cur.execute("SET LOCAL lock_timeout = '5s'")  # whole run is one transaction (single commit below)

    # --- 0. part number printed in the name ("OIL FILTER (PACKED 1635686700)") ---
    cur.execute(r"""
    UPDATE atlas_parts_catalog
    SET part_number = regexp_replace(substring(part_name from '(?<!\d)(\d{4} ?\d{4} ?\d{2})(?!\d)'),
                                     '^(\d{4}) ?(\d{4}) ?(\d{2})$', '\1 \2 \3'),
        remarks = concat_ws('; ', remarks, 'part_number taken from name')
    WHERE part_number IS NULL
      AND part_name ~ '(?<!\d)\d{4} ?\d{4} ?\d{2}(?!\d)'
    """)
    print(f'part_number из названия: {cur.rowcount} строк')

    # --- 1. is_kit ---------------------------------------------------------
    cur.execute(f"""
    WITH ordered AS (
        SELECT id, source_file, source_page, ref, remarks, part_number, is_kit,
               {KIT_RULE} AS kit_new,
               SUM(CASE WHEN remarks IS DISTINCT FROM 'part of assembly above' THEN 1 ELSE 0 END)
                   OVER (PARTITION BY source_file, source_page ORDER BY id) AS grp
        FROM atlas_parts_catalog
    ), anchors AS (  -- first non-bullet row of each bullet block = the assembly/kit above
        SELECT DISTINCT ON (source_file, source_page, grp) source_file, source_page, grp,
               id AS anchor_id, part_number AS anchor_pn, kit_new AS anchor_is_kit
        FROM ordered ORDER BY source_file, source_page, grp, id
    ), demoted AS (
        SELECT o.id,
               CASE WHEN o.remarks = 'part of assembly above' AND o.ref IS NULL
                         AND a.anchor_is_kit AND a.anchor_id < o.id AND a.anchor_pn IS NOT NULL
                    THEN a.anchor_pn END AS parent_kit
        FROM ordered o JOIN anchors a USING (source_file, source_page, grp)
        WHERE o.is_kit AND NOT COALESCE(o.kit_new, false)
    )
    UPDATE atlas_parts_catalog c
    SET is_kit = false,
        remarks = CASE WHEN d.parent_kit IS NULL THEN c.remarks
                       ELSE concat_ws('; ', c.remarks, 'component of kit ' || d.parent_kit) END
    FROM demoted d WHERE c.id = d.id
    RETURNING d.parent_kit IS NOT NULL
    """)
    res = [r[0] for r in cur.fetchall()]
    print(f'is_kit: снято с {len(res)} строк, из них с найденным родительским китом: {sum(res)}')
    cur.execute(f"UPDATE atlas_parts_catalog SET is_kit = true WHERE NOT is_kit AND {KIT_RULE}")
    print(f'is_kit: выставлено {cur.rowcount} строкам по правилу')

    # --- 2. models ---------------------------------------------------------
    cur.execute("""
    CREATE TABLE IF NOT EXISTS atlas_parts_models (
        part_id int NOT NULL REFERENCES atlas_parts_catalog(id) ON DELETE CASCADE,
        model_normalized text NOT NULL,
        PRIMARY KEY (part_id, model_normalized)
    )""")
    cur.execute("CREATE INDEX IF NOT EXISTS atlas_parts_models_model ON atlas_parts_models(model_normalized)")
    # DELETE, not TRUNCATE: MVCC-safe, readers keep seeing the old links until commit
    # instead of blocking on ACCESS EXCLUSIVE; the whole rebuild is one transaction.
    cur.execute("DELETE FROM atlas_parts_models")

    # fallback models = folder name / file-name prefix given as a range ("GA30-37-45",
    # "GA37+-75", "GA37-55VSD including VSD+"), not a model list from the title page
    cur.execute("SELECT DISTINCT model FROM atlas_parts_catalog WHERE model IS NOT NULL")
    mapping, fallback = [], []
    for (model,) in cur.fetchall():
        if re.search(r'GA\s?\d+\+?-\d|including', model):
            fallback.append(model)
            continue
        for norm in normalize(model):
            mapping.append((model, norm))
        print(f'  {model[:70]:<70} -> {", ".join(normalize(model))}')
    cur.execute("CREATE TEMP TABLE model_map (model text, model_normalized text)")
    execute_values(cur, "INSERT INTO model_map VALUES %s", mapping)
    cur.execute("""
    INSERT INTO atlas_parts_models (part_id, model_normalized)
    SELECT c.id, mm.model_normalized
    FROM atlas_parts_catalog c JOIN model_map mm ON mm.model = c.model
    ON CONFLICT DO NOTHING""")
    print(f'atlas_parts_models: вставлено {cur.rowcount} связей')
    cur.execute("SELECT count(*) FROM atlas_parts_catalog WHERE model = ANY(%s)", (fallback,))
    print(f'Пропущено как папка/имя файла: {cur.fetchone()[0]} строк, значения: {fallback}')

    # --- 3. narrow links to models stated in the row itself ----------------
    cur.execute(r"""
    SELECT c.id, c.remarks, array_agg(pm.model_normalized)
    FROM atlas_parts_catalog c JOIN atlas_parts_models pm ON pm.part_id = c.id
    WHERE c.remarks ~ 'MODEL:GA' OR c.remarks ~ '^(MAS )?GA ?\d'
    GROUP BY c.id, c.remarks""")
    new_links, stats = [], {'code': 0, 'remark': 0, 'same_as_cover': 0, 'not_parsed': 0}
    for pid, remarks, cover in cur.fetchall():
        kind, cands = row_models(remarks)
        if not cands:
            stats['not_parsed'] += 1
            continue
        models = resolve(cands, cover)
        if set(models) == set(cover):
            stats['same_as_cover'] += 1
            continue
        stats[kind] += 1
        new_links += [(pid, m) for m in models]
    ids = sorted({p for p, _ in new_links})
    cur.execute("DELETE FROM atlas_parts_models WHERE part_id = ANY(%s)", (ids,))
    execute_values(cur, "INSERT INTO atlas_parts_models (part_id, model_normalized) VALUES %s",
                   new_links, page_size=5000)
    print(f'Сужено по кодам MODEL: {stats["code"]}, по началу remarks: {stats["remark"]}; '
          f'уже совпадало с обложкой: {stats["same_as_cover"]}; не распознано: {stats["not_parsed"]}')
    conn.commit()
    conn.close()


if __name__ == '__main__':
    main()
