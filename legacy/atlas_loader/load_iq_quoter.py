import xlrd, msoffcrypto, io, os
import psycopg2
from psycopg2.extras import execute_values

SRC = "/opt/atlas-manuals/IQ_Quoter/IQ_Free_Quoter2010_decrypted.xls"
PASSWORD = os.environ.get("XLS_PASSWORD", "")  # пароль xls — только в .env; на случай если залили ещё зашифрованную версию

# Git: подключение из переменных .env (PG_*), в оригинале значения были прямо в коде
conn = psycopg2.connect(host=os.environ.get("PG_HOST", "localhost"), port=int(os.environ.get("PG_PORT", "5432")),
                        dbname=os.environ["PG_DB"], user=os.environ["PG_USER"],
                        password=os.environ["PG_PASSWORD"])
cur = conn.cursor()

with open(SRC, "rb") as f:
    data = f.read()
try:
    office = msoffcrypto.OfficeFile(io.BytesIO(data))
    office.load_key(password=PASSWORD)
    buf = io.BytesIO()
    office.decrypt(buf)
    wb = xlrd.open_workbook(file_contents=buf.getvalue())
except Exception:
    wb = xlrd.open_workbook(file_contents=data)

# 1) регистрируем файл как источник
size = os.path.getsize(SRC)
cur.execute("""
    INSERT INTO manuals_inventory (full_path, filename, extension, top_folder, parent_folder, size_bytes, brand_guess)
    VALUES (%s, %s, %s, %s, %s, %s, %s)
    RETURNING id
""", (SRC, os.path.basename(SRC), "xls", "IQ_Quoter", "atlas-manuals", size, "Atlas Copco"))
source_id = cur.fetchone()[0]
conn.commit()
print("manuals_inventory id =", source_id)

# 2) глобальный прайс-лист (~47 500 позиций): артикул / описание / цена в remarks
sh = wb.sheet_by_name("Parts list external")
rows = []
for r in range(1, sh.nrows):
    part_no = sh.cell_value(r, 0)
    if part_no in ("", None):
        continue
    part_no_str = str(part_no)
    if part_no_str.endswith(".0"):
        part_no_str = part_no_str[:-2]
    cost, price, descr = sh.cell_value(r, 1), sh.cell_value(r, 2), sh.cell_value(r, 3)
    remarks = f"IQ Quoter: себестоимость {cost}€ / цена {price}€"
    rows.append((source_id, part_no_str, descr, False, remarks))

execute_values(cur, """
    INSERT INTO atlas_parts_catalog (source_file, part_number, part_name, is_kit, remarks)
    VALUES %s
""", rows, page_size=2000)
conn.commit()
print("Parts list external загружено:", len(rows))

# 3) состав сервисных наборов — помечаем is_kit и дописываем состав в remarks
sh2 = wb.sheet_by_name("Kit Content")
kit_map = {}
for r in range(1, sh2.nrows):
    kit = sh2.cell_value(r, 0)
    if kit in ("", None):
        continue
    kit_str = str(kit)
    if kit_str.endswith(".0"):
        kit_str = kit_str[:-2]
    parts = []
    for c in range(1, sh2.ncols):
        v = sh2.cell_value(r, c)
        if v in ("", None):
            continue
        vs = str(v)
        if vs.endswith(".0"):
            vs = vs[:-2]
        parts.append(vs)
    if parts:
        kit_map[kit_str] = parts

updated = 0
for kit_code, parts in kit_map.items():
    cur.execute("""
        UPDATE atlas_parts_catalog
        SET is_kit = TRUE,
            remarks = COALESCE(remarks, '') || ' | Состав набора: ' || %s
        WHERE source_file = %s AND part_number = %s
    """, (", ".join(parts), source_id, kit_code))
    updated += cur.rowcount
conn.commit()
print("Kit Content: помечено наборов —", updated, "из", len(kit_map))

cur.close()
conn.close()
