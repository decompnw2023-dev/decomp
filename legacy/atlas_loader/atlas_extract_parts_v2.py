"""Extract Atlas Copco parts lists / service kits from PDFs into atlas_parts_catalog.

Usage: atlas_extract_parts_v2.py [--apply] [--csv FILE] [--log FILE] [--only SUBSTR ...] FOLDER [FOLDER ...]
FOLDER = manuals_inventory.top_folder, e.g. "GA90-160 (2018)".

12.12.2026 (новый сервер): по умолчанию СУХОЙ ПРОГОН — база не нужна и не трогается,
PDF берутся из папки $MANUALS_ROOT/Industrial Manuals/<FOLDER> (вложенные папки тоже).
С --apply — как раньше: список файлов из manuals_inventory, по каждому файлу
DELETE своих строк + INSERT. Пути в описи начинаются с /opt/atlas-manuals —
заменяются на $MANUALS_ROOT (по умолчанию тот же /opt/atlas-manuals).
"""
import argparse
import csv
import os
import re
import sys
import traceback

import pdfplumber
import pypdfium2 as pdfium

_ap = argparse.ArgumentParser()
_ap.add_argument('folders', nargs='+', help='top-level folders (manuals_inventory.top_folder)')
_ap.add_argument('--apply', action='store_true', help='write to the database (default: dry run, no DB)')
_ap.add_argument('--csv', help='dry run: save all extracted rows to this CSV for checking')
_ap.add_argument('--log', default='atlas_parts_unparsed.txt', help='log of skipped / empty files')
_ap.add_argument('--only', nargs='*', default=[], help='optional substrings of paths, for test runs')
_args = _ap.parse_args()
FOLDERS = tuple(_args.folders)
LOG_PATH = _args.log
ONLY = _args.only
OLD_ROOT = '/opt/atlas-manuals'
MANUALS_ROOT = os.environ.get('MANUALS_ROOT', OLD_ROOT).rstrip('/\\')
IM_ROOT = os.path.join(MANUALS_ROOT, 'Industrial Manuals')

PN = r'\d{4} \d{4} \d{2}'
QTY = r'\d+|AR'
# Ref: "1020", "1 005" (split by the PDF layout) or a 5-digit ref
REF = r'\d{4,5}|\d \d{3}'

HDR_AC = re.compile(r'Ref\.?\s+Part\s*number\s+Qty\s+Name', re.I)
# "Pos Qty Partnumber [R/S] Name", truncated "Po Qty Name", or no Partnumber column at all
HDR_B = re.compile(r'\bPos?\s+Qty\s+(?P<pncol>Part\s*number\s+)?(?:R/S\s+)?Name\b', re.I)
KIT_PAGE = re.compile(r'^\s*(\d+\s*-?\s*)?Service\s*kits\b(?!\s*:)', re.I | re.M)

ROW = re.compile(rf'^(?:(?P<ref>{REF})(?! \d{{4}} \d{{2}}\b) )?(?:(?P<pn>{PN}) )?(?P<dot>•+ ?)?(?P<qty>{QTY}) (?P<name>[A-Za-z(<"\'].*)$')
BULLET_NOQTY = re.compile(rf'^(?P<pn>{PN}) • ?(?P<name>[A-Za-z(].*)$')
FRAGMENT = re.compile(rf'^{PN}$', re.M)  # a part number alone on a line = broken row
UNIT = re.compile(r'^(psig|psi|bar|hrs?|V|Hz|kW|hp|mm|l|°[CF])\b', re.I)
PUA = re.compile('[\ue000-\uf8ff]')
VARIANT = re.compile(rf'^(?P<pn>{PN})(?: (?P<rem>\S.*))?$')
KIT_REF = re.compile(rf'Service kits:\s*(?P<pn>{PN})\s*-\s*(?P<name>.+)')
# drawing parts list: Pos 1-4 digits or sub-position "1.4"; PN 10 digits, "0147 1963 08" or "--" (kit content)
ROW_B = re.compile(rf'(?<![\d.])(?P<ref>\d{{1,4}}(?:\.\d+)?) (?P<qty>\d+|AR) (?P<pn>\d{{10}}|{PN}|--) (?:[RS] )?(?P<name>[A-Z][A-Z0-9 .,/()+\-]*[A-Z0-9)])')
ROW_B_NOPN = re.compile(r'^(?P<ref>\d{1,3}) (?P<qty>\d+) (?P<name>[A-Z][A-Z0-9 .,/()+\-]*[A-Z0-9)])$', re.M)
# kit number from the drawing caption: "Service kit number: 2901 1618 00", "... 2901 1619 00 and 2901 1620 00"
KIT_NUMBER = re.compile(rf'kit\s+number\s*:?\s*(?P<pns>{PN}(?:\s*(?:and|,|/|&)\s*{PN})*)', re.I)
KIT_TITLE = re.compile(r'^(?:[A-Z0-9][A-Z0-9 &°/+\-.,()]*&\n\s*)?[A-Z0-9][A-Z0-9 &°/+\-.,()]*\bKITS?\b[A-Z0-9 &°/+\-.,()]*$', re.M)
GENERIC_KIT = re.compile(rf'(?<![\d ])(?P<pn>29\d\d \d{{4}} \d\d)(?![\d])[\s\-–:]*(?P<name>[^\n]{{0,80}}?\bkits?\b[^\n]{{0,40}})', re.I)
VALIDITY = re.compile(r'\s(?=\(\d\d/\d\d/\d{4}|MODEL:|\(\.\.\.)')
SERIAL = re.compile(r'\b([A-Z]{3})\s?-?\s?(\d{3})\s?(\d{3})\b')


def norm_ref(r):
    return r.replace(' ', '') if r else None


def norm_qty(q):
    return int(q) if q and q.isdigit() and int(q) < 100 else None  # larger = merged columns


def fmt_pn10(s):
    return f'{s[:4]} {s[4:8]} {s[8:]}'


def page_texts(path):
    pdf = pdfium.PdfDocument(path)
    try:
        for i in range(len(pdf)):
            pg = pdf[i]
            tp = pg.get_textpage()
            t = tp.get_text_range()
            tp.close()
            pg.close()
            t = PUA.sub('', t)  # private-use glyphs (bullet icons)
            yield i, t.replace('\r', '').replace('\ufffe', '-')
    finally:
        pdf.close()


def garbled(pages):
    text = ''.join(pages)
    visible = [ch for ch in text if not ch.isspace()]
    good = sum((ch.isascii() and ch.isalnum()) or ch in '.,-()/:' for ch in visible)
    return len(visible) > 200 and good / len(visible) < 0.6


def detect_meta(first_pages, fname, top_folder):
    joined = '\n'.join(first_pages)
    flat = re.sub(r'\s+', ' ', joined)
    serial = None
    m = re.search(r'(from following serial|from serial|following serial)', flat, re.I)
    if m:
        s = SERIAL.search(flat, m.end(), m.end() + 160)
        if s:
            serial = f'{s.group(1)} {s.group(2)} {s.group(3)}'
    if not serial:
        s = re.search(r'from\s*' + SERIAL.pattern, fname)
        if s:
            serial = f'{s.group(1)} {s.group(2)} {s.group(3)}'

    model = None
    lines = [l.strip() for l in joined.split('\n')]
    for i, l in enumerate(lines):
        if re.match(r'^(MAS )?GA ?\d', l) and len(l) < 160 and not re.search(PN, l):
            block = [l]
            for nxt in lines[i + 1:i + 5]:
                if (block[-1].endswith(',') or block[-1].endswith(' GA') or nxt.startswith('(')
                        or nxt.startswith(',') or re.match(r'^(MAS )?GA ?\d', nxt)
                        or re.match(r'^-? ?\.\.\.\)', nxt)
                        or re.match(r'^(VSD|\+)', nxt)):  # wrapped "…, GA 132" / "VSD+, GA 160 VSD+"
                    block.append(nxt)
                else:
                    break
            model = re.sub(r'\s*\([^)]*\)', '', ' '.join(block))
            model = re.sub(r'\s+', ' ', model).strip(' ,')
            model = re.sub(r'(?<=[\dD]) \+', '+', model)[:200]  # "GA 90 +" -> "GA 90+", "VSD +" -> "VSD+"
            break
    if not model:
        prefix = fname.split('_')[0]
        model = prefix if prefix.upper().startswith('GA') else top_folder
    return model, serial


def parse_file(fid, path, top_folder):
    fname = os.path.basename(path)
    rows, first, total_chars = [], [], 0
    docno = None
    cur = None  # current assembly/header: dict(ref, qty, name)
    seen_kits = set()
    plumber, plumber_pages = None, 0

    def emit(page, ref, pn, name, qty, is_kit, remarks=None):
        name = (name or '').strip() or None
        rows.append((page, norm_ref(ref), pn, name, norm_qty(qty),
                     bool(is_kit or (name and re.search(r'\bkits?\b', name, re.I))),
                     (remarks or '').strip() or None))

    for pno, text in page_texts(path):
        total_chars += len(text.strip())
        if pno < 6:
            first.append(text)
            if not docno:
                m = re.search(rf'No\.\s*({PN})', text)
                docno = m.group(1) if m else None
        page = pno + 1
        has_ac, has_b = HDR_AC.search(text), HDR_B.search(text)

        page_kits = []  # kit numbers from a drawing caption, checked in every branch
        for m in KIT_NUMBER.finditer(text):
            page_kits += re.findall(PN, m.group('pns'))
        if page_kits:
            t = KIT_TITLE.search(text)
            kit_name = re.sub(r'\s+', ' ', t.group(0)).strip() if t else None
            for key in page_kits:
                if key != docno and key not in seen_kits:
                    seen_kits.add(key)
                    emit(page, None, key, kit_name or 'service kit', None, True, 'kit number from drawing caption')

        if has_ac and len(FRAGMENT.findall(text)) >= 3:
            # pdfium split table rows into pieces; pdfplumber regroups words by y-position
            if plumber is None:
                plumber = pdfplumber.open(path)
            pg = plumber.pages[pno]
            text = PUA.sub('', pg.extract_text() or text)
            pg.close()
            plumber_pages += 1

        if has_ac:
            kit_page = bool(KIT_PAGE.search(text))
            for raw in text.split('\n'):
                line = re.sub(r'\s+', ' ', raw).strip()
                if not line or HDR_AC.match(line):
                    continue
                if docno and (line.startswith(docno) or line.endswith(docno)
                              or re.fullmatch(rf'\d+ {docno}|{docno} \d+', line)):
                    continue
                m = KIT_REF.search(line)
                if m:
                    key = m.group('pn')
                    if key not in seen_kits:
                        seen_kits.add(key)
                        emit(page, None, key, m.group('name'), None, True)
                    continue
                if line.startswith('Substituted by') or re.match(rf'^{PN} - ', line):
                    continue
                if re.fullmatch(r'(\d+) .+ \1', line) and not re.search(PN, line):
                    cur = None  # chapter title, e.g. "19 Bodywork 19"
                    continue
                m = re.fullmatch(rf'({REF}) ([A-Za-z(].*)', line)
                if m:  # position without Qty: quantities follow on the variant lines
                    cur = {'ref': m.group(1), 'qty': None, 'name': m.group(2)}
                    continue
                m = ROW.match(line)
                if m and not (m.group('pn') is None and m.group('ref') is None and m.group('dot')):
                    name, remarks = m.group('name'), None
                    parts = VALIDITY.split(name, maxsplit=1)
                    if len(parts) == 2:
                        name, remarks = parts
                    if (m.group('pn') and not m.group('ref') and not m.group('dot')
                            and cur and cur['qty'] is None):
                        # variant with its own Qty under a header without Qty
                        emit(page, cur['ref'], m.group('pn'), cur['name'], m.group('qty'), kit_page, name)
                    elif (m.group('pn') and not m.group('ref') and not m.group('dot') and cur
                            and UNIT.match(name)):
                        # variant whose remark is a setting, e.g. "0830 1008 39 100 psig"
                        emit(page, cur['ref'], m.group('pn'), cur['name'], cur['qty'], kit_page,
                             f"{m.group('qty')} {name}")
                    elif m.group('pn'):
                        ref = m.group('ref') or (cur['ref'] if m.group('dot') and cur else None)
                        emit(page, ref, m.group('pn'), name, m.group('qty'), kit_page,
                             remarks or ('part of assembly above' if m.group('dot') else None))
                        if not m.group('dot'):
                            cur = {'ref': m.group('ref'), 'qty': m.group('qty'), 'name': name}
                    else:
                        cur = {'ref': m.group('ref'), 'qty': m.group('qty'), 'name': name}
                    continue
                m = BULLET_NOQTY.match(line)
                if m:
                    emit(page, cur and cur['ref'], m.group('pn'), m.group('name'), None, kit_page,
                         'part of assembly above')
                    continue
                m = VARIANT.match(line)
                if m:
                    rem = m.group('rem')
                    if rem and rem.isdigit():
                        continue  # page footer like "2930 7052 03 11"
                    q = re.match(rf'^({QTY}) (\S.*)$', rem or '')
                    if cur and cur['qty'] is None and q:
                        # "1625 7676 00 2 200V": own Qty, remark starting with a digit
                        emit(page, cur['ref'], m.group('pn'), cur['name'], q.group(1), kit_page, q.group(2))
                    elif cur:
                        emit(page, cur['ref'], m.group('pn'), cur['name'], cur['qty'], kit_page, rem)
                    else:
                        emit(page, None, m.group('pn'), rem, None, kit_page)
                    continue
                if kit_page and re.search(r'\bkit\b', line, re.I) and not re.search(r'\d{4}', line):
                    cur = {'ref': None, 'qty': None, 'name': line}  # kit header without qty
                    continue
                # continuation of the previous variant's remark ("IEC 230V/50Hz", "(A/W)")
                if (rows and rows[-1][0] == page and cur and rows[-1][3] == (cur['name'] or '').strip()
                        and len(line) <= 40 and not re.match(r'^\d', line)):
                    r = rows[-1]
                    rows[-1] = r[:6] + (((r[6] or '') + ' ' + line).strip(),)
        elif KIT_PAGE.search(text) and re.search(r'^\s*Qty Name\s*$', text, re.M):
            kit = None  # new-style (2016+) service kit chapter: "PN - NAME" + "Qty Name" contents
            for raw in text.split('\n'):
                line = re.sub(r'\s+', ' ', raw).strip()
                m = re.match(rf'^({PN}) - (.+)$', line)
                if m:
                    kit = m.group(1)
                    if kit not in seen_kits:
                        seen_kits.add(kit)
                        emit(page, None, kit, m.group(2), None, True)
                    continue
                m = re.match(rf'^({QTY}) ([A-Za-z(].*)$', line)
                if m and kit:
                    rows.append((page, None, None, m.group(2), norm_qty(m.group(1)), False,
                                 f'component of kit {kit}'))
        elif has_b:
            flat = re.sub(r'[ \t]+', ' ', text)
            kit_rem = f"component of kit {' / '.join(page_kits)}" if page_kits else 'drawing parts list; no part number'
            if has_b.group('pncol'):
                for m in ROW_B.finditer(flat):
                    pn = m.group('pn')
                    if pn == '--':  # kit content listed without part numbers
                        rows.append((page, norm_ref(m.group('ref')), None, m.group('name').title(),
                                     norm_qty(m.group('qty')), False, kit_rem))
                        continue
                    emit(page, m.group('ref'), pn if ' ' in pn else fmt_pn10(pn), m.group('name').title(),
                         m.group('qty'), False, 'drawing parts list')
            else:  # "Po Qty Name": no Partnumber column
                for m in ROW_B_NOPN.finditer(re.sub(r' *\n *', '\n', flat)):
                    rows.append((page, norm_ref(m.group('ref')), None, m.group('name').title(),
                                 norm_qty(m.group('qty')), False, kit_rem))
        else:
            for m in GENERIC_KIT.finditer(text):
                key = m.group('pn')
                if key != docno and key not in seen_kits:
                    seen_kits.add(key)
                    emit(page, None, key, re.sub(r'\s+', ' ', m.group('name')).strip(' -–:'), None, True)

    if plumber is not None:
        plumber.close()
    if not rows and total_chars >= 200:
        m = re.match(rf'^({PN})\b', fname)
        if not m and re.search(r'kit', fname, re.I):
            m = re.match(rf'^({PN})(?!\d)', fname)  # "2901 1618 00_thermostat kit…": no \b before "_"
        if m:  # single kit sheet (CAD drawing): at least record the kit itself
            name = re.sub(r'\s+', ' ', re.sub(rf'^{PN}|\.pdf$|\([^)]*\)|\[\d\]|\d{{10}}(-\d+)*', ' ', fname)).strip(' -_')
            rows.append((1, None, m.group(1), name or None, None, True,
                         'kit taken from file name; contents not parsed'))
    return rows, first, total_chars, plumber_pages


def local_files():
    """Dry run: PDFs straight from the folder, no database (id = None)."""
    out = []
    for top in FOLDERS:
        base = os.path.join(IM_ROOT, top)
        if not os.path.isdir(base):
            print(f'НЕТ ПАПКИ: {base}', flush=True)
            continue
        for d, _, names in os.walk(base):
            for n in sorted(names):
                if n.lower().endswith('.pdf'):
                    out.append((None, os.path.join(d, n), top))
    return sorted(out, key=lambda f: f[1])


def db_connect():
    import psycopg2
    # Git: подключение из переменных .env (PG_*), было — чтение /opt/postgres/.env на старом сервере
    return psycopg2.connect(host=os.environ.get('PG_HOST', '127.0.0.1'), port=int(os.environ.get('PG_PORT', '5432')),
                            dbname=os.environ['PG_DB'], user=os.environ['PG_USER'],
                            password=os.environ['PG_PASSWORD'])


def main():
    conn = cur = None
    if _args.apply:
        from psycopg2.extras import execute_values
        conn = db_connect()
        cur = conn.cursor()
        cur.execute("""
        CREATE TABLE IF NOT EXISTS atlas_parts_catalog (
            id serial primary key,
            source_file int references manuals_inventory(id),
            model text,
            serial_from text,
            ref text,
            part_number text,
            part_name text,
            qty int,
            is_kit boolean,
            remarks text,
            source_page int,
            extracted_at timestamp default now()
        )""")
        cur.execute("CREATE INDEX IF NOT EXISTS atlas_parts_catalog_pn ON atlas_parts_catalog(part_number)")
        cur.execute("CREATE INDEX IF NOT EXISTS atlas_parts_catalog_src ON atlas_parts_catalog(source_file)")
        conn.commit()
        cur.execute("SELECT id, full_path, top_folder FROM manuals_inventory "
                    "WHERE extension='pdf' AND top_folder = ANY(%s) ORDER BY id", (list(FOLDERS),))
        files = [(fid, MANUALS_ROOT + p[len(OLD_ROOT):] if p.startswith(OLD_ROOT) else p, top)
                 for fid, p, top in cur.fetchall()]
    else:
        print('СУХОЙ ПРОГОН: база не используется, ничего не записывается.\n', flush=True)
        files = local_files()
    files = [f for f in files if not ONLY or any(s in f[1] for s in ONLY)]

    csv_f = csv_w = None
    if _args.csv and not _args.apply:
        csv_f = open(_args.csv, 'w', newline='', encoding='utf-8-sig')
        csv_w = csv.writer(csv_f, delimiter=';')
        csv_w.writerow(['file', 'model', 'serial_from', 'page', 'ref', 'part_number', 'part_name',
                        'qty', 'is_kit', 'remarks'])

    ok, empty, skipped = [], [], []
    new_rows = new_kits = deleted = 0
    for n, (fid, path, top) in enumerate(files, 1):
        name = os.path.relpath(path, IM_ROOT)
        try:
            rows, first, chars, pl_pages = parse_file(fid, path, top)
            if not rows and chars < 200:
                skipped.append((name, 'нет текстового слоя (скан), нужен OCR'))
                status = 'SCAN'
            elif not rows and garbled(first):
                skipped.append((name, 'текстовый слой нечитаем (битая кодировка или плохой OCR), нужен OCR'))
                status = 'GARBLED'
            else:
                model, serial = detect_meta(first, os.path.basename(path), top)
                if _args.apply:
                    cur.execute("DELETE FROM atlas_parts_catalog WHERE source_file=%s", (fid,))
                    deleted += cur.rowcount
                    execute_values(cur, """INSERT INTO atlas_parts_catalog
                        (source_file, model, serial_from, source_page, ref, part_number, part_name,
                         qty, is_kit, remarks) VALUES %s""",
                        [(fid, model, serial) + r for r in rows], page_size=1000)
                    conn.commit()
                elif csv_w:
                    for r in rows:
                        csv_w.writerow([name, model, serial] + list(r))
                new_rows += len(rows)
                new_kits += sum(1 for r in rows if r[5])
                (ok if rows else empty).append((name, len(rows)))
                status = f'{len(rows)} rows' + (f' (pdfplumber: {pl_pages} p.)' if pl_pages else '')
                status += f' | model={model!r} serial={serial!r}'
        except Exception as e:
            if conn:
                conn.rollback()
            skipped.append((name, f'ошибка: {e!r}'[:300]))
            traceback.print_exc(limit=2)
            status = 'ERROR'
        print(f'[{n}/{len(files)}] {status}  {name}', flush=True)

    if csv_f:
        csv_f.close()
    with open(LOG_PATH, 'w', encoding='utf-8') as f:
        f.write('# Не удалось разобрать\n')
        for n_, why in skipped:
            f.write(f'{n_}\t{why}\n')
        f.write('\n# Текст есть, но запчастей/китов не найдено\n')
        for n_, _ in empty:
            f.write(f'{n_}\n')

    print(f'\nФайлов всего: {len(files)}')
    print(f'Успешно, с данными: {len(ok)}')
    print(f'Текст есть, данных нет: {len(empty)}')
    print(f'Пропущено: {len(skipped)}')
    for n_, why in skipped:
        print(f'  - {n_}  [{why}]')
    print(f'Строк из этих файлов: {new_rows} (из них is_kit: {new_kits})')
    if _args.apply:
        print(f'Удалено старых строк этих файлов: {deleted}')
        cur.execute("SELECT count(*), count(*) FILTER (WHERE is_kit) FROM atlas_parts_catalog")
        total, kits = cur.fetchone()
        print(f'Строк в atlas_parts_catalog: {total} (из них is_kit: {kits})')
        conn.close()
    else:
        print('Сухой прогон: в базу ничего не записано.')


if __name__ == '__main__':
    main()
