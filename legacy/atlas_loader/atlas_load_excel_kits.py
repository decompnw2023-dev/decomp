"""Load Atlas Copco Excel service-kit workbooks into atlas_parts_catalog.

Usage:
  atlas_load_excel_kits.py                 dry run: parse, print the report, write nothing
  atlas_load_excel_kits.py --apply         replace the rows of these source files in atlas_parts_catalog
  options: --only SUBSTR (document label filter), --report FILE (dry-run JSON dump)

Only the latest edition of each document is loaded as-is; older editions contribute just the
part numbers that disappeared in the latest edition (remarks 'superseded …').
Rows carry serial_from/serial_to (column serial_to must exist before --apply).
Links to models are built later by atlas_postprocess_v2.py from the model column, so every model
string written here is checked against its normalize().
"""
import argparse
import collections
import importlib.util
import importlib.machinery
import json
import os
import re
import sys
import warnings

import openpyxl
import xlrd

warnings.filterwarnings('ignore')

ROOT = '/opt/atlas-manuals/Industrial Manuals/'
_spec = importlib.util.spec_from_file_location(
    'atlas_postprocess_v2', '/root/atlas_postprocess_v2.py',
    loader=importlib.machinery.SourceFileLoader('atlas_postprocess_v2', '/root/atlas_postprocess_v2.py'))
_pp = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_pp)  # only the module body; main() is not called
normalize = _pp.normalize


def S(a, b=None, c=None):
    """serial range: (serial_from, serial_to, condition text from the document)"""
    return (a, b, c)


# ---------------------------------------------------------------------------------------------
# Documents. 'ranges' maps a matrix / model sheet to its serial range, per unit type
# ('fixed' = fixed speed, 'vsd' = VSD units). Texts are copied from the Overview sheets.
DOCS = [
    {
        'label': '2946 1093 18 ed25', 'kind': 'matrix',
        'path': 'GA90-160 (2008-2014)/2946 1093 18_ed25 GA90_GA110_GA132_plus_GA110VSD_GA132VSD_GA160VSD_MAS_Service_kits_EN (2023-01).xls',
        'matrix': {
            'Overview units sn < APF190647': {
                'fixed': S(None, 'APF 190 647', 'sn GA90+ - 160 < APF190647'),
                'vsd': S(None, 'APF 190 647', 'sn GA110VSD - 160VSD < APF190647')},
            'Overview units sn ≥ APF190647': {
                'fixed': S('APF 190 647', 'APF 196 375', 'APF190647 <= sn GA90+ - 160 <= APF196375; higher sn: see overlap list 2008 vs 2014'),
                'vsd': S('APF 190 647', 'APF 198 478', 'APF190647 <= sn GA110VSD - 160VSD <= APF198478; higher sn: see overlap list 2008 vs 2014')},
        },
        'older': [
            ('GA90-160 (2008-2014)/2946 1093 18_ed22 GA90_GA110_GA132_plus_GA110VSD_GA132VSD_GA160VSD_MAS_Service_kits_EN.xls', '2946 1093 18 ed22'),
            ('GA90-160 (2008-2014)/2946 1093 18_Ed20 GA90_GA110_GA132_plus_GA110VSD_GA132VSD_GA160VSD_MAS_Service_kits_EN.xlsx', '2946 1093 18 ed20'),
            ('GA90-160 (2008-2014)/2946 1093 18_ed19 GA90_GA110_GA132_plus_GA110VSD_GA132VSD_GA160VSD_MAS_Service_kits_EN.xlsx', '2946 1093 18 ed19'),
            ('GA90-160 (2008-2014)/2946 1093 17_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 17'),
            ('GA90-160 (2008-2014)/2946 1093 16_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 16'),
            ('GA90-160 (2008-2014)/2946 1093 15_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 15'),
            ('GA90-160 (2008-2014)/2946 1093 14_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 14'),
            ('GA90-160 (2008-2014)/2946 1093 13_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 13'),
            ('GA90-160 (2008-2014)/2946 1093 12 Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 12'),
            ('GA90-160 (2008-2014)/2946 1093 11_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 11'),
            ('GA90-160 (2008-2014)/2946 1093 10_Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 10'),
            ('GA90-160 (2008-2014)/2946 1093 09 Service kits GA90+ 110(+) 132(+) 160(+) GA110VSD GA132VSD GA160VSD & MAS.xls', '2946 1093 09'),
        ],
        # older editions have a single matrix sheet without the serial split
        'older_matrix': {'Overview units': {'fixed': S(None, 'APF 196 375', 'sn GA90+ - 160 (older edition)'),
                                            'vsd': S(None, 'APF 198 478', 'sn GA110VSD - 160VSD (older edition)')}},
    },
    {
        'label': '2946 1886 00 ed07', 'kind': 'matrix',
        'path': 'GA90-160 (2014-2018)/2946 1886 00 ed07 GA_90_plus_160_VSD_Service_kits_EN (Gazelle 2023-01)).xlsm',
        'matrix': {
            'Overview units': {
                'fixed': S('APF 198 570', 'APF 225 527', 'APF198570 < sn GA90+ - 160 < APF225527; APF196393-198570 and APF225527-236963: see overlap lists'),
                'vsd': S('APF 201 152', 'APF 225 527', 'APF201152 < sn GA110VSD - 160VSD <= APF225527; APF198489-201152 and APF225527-234036: see overlap lists')},
            'Overview units ID': 'all',  # ID (integrated dryer) options: unit column = whole range
        },
        'older': [
            ('GA90-160 (2014-2018)/2946 1886 00 ed02 GA_90_plus_160_VSD_Service_kits_EN (Gazelle).xlsm', '2946 1886 00 ed02'),
            ('GA90-160 (2014-2018)/2946 1886 00 ed01 GA_90_plus_160_VSD_Service_kits_EN  (Gazelle).xlsx', '2946 1886 00 ed01'),
            ('GA90-160 (2014-2018)/2946 1886 00 ed00 Service kits GA 90+-160(VSD) (Gazelle).xls', '2946 1886 00 ed00'),
        ],
    },
    {
        'label': '2946 2204 00 ed08', 'kind': 'matrix',
        'path': 'GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed08 (2023-01).xlsm',
        'matrix': {
            # upper bounds in the Overview (<= APF238470 / APF238472) are just the last sn at the time of
            # the edition, so serial_to stays empty for the current generation
            'Overview units (1)': {
                'fixed': S('APF 236 961', None, 'APF236961 <= sn GA90+ - 160 A3; APF225527-236961: see overlap list 2014 vs 2018'),
                'vsd': S('APF 234 036', None, 'APF234036 <= sn GA110-160VSD+ A3; APF225527-234036: see overlap list 2014 vs 2018')},
            'Overview units ID': 'all',
        },
        'older': [
            ('GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed07 (2022-10).xlsm', '2946 2204 00 ed07 (2022-10)'),
            ('GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed07 (2022-06).xlsm', '2946 2204 00 ed07 (2022-06)'),
            ('GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed06.xlsm', '2946 2204 00 ed06'),
            ('GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed01.xlsm', '2946 2204 00 ed01'),
            ('GA90-160 (2018)/GA90+-160_GA110-160VSD+(2018 generation)_Service_Kits_EN_2946220400 ed00.xlsm', '2946 2204 00 ed00'),
        ],
        'older_matrix': {'Overview units': {'fixed': S('APF 236 961', None, 'sn GA90+ - 160 A3 (older edition)'),
                                            'vsd': S('APF 234 036', None, 'sn GA110-160VSD+ A3 (older edition)')}},
    },
    {
        # "ed 01" and "(2020-01)" have identical content; (2020-01) is the dated copy of ed01
        'label': '2946 2110 00 ed01 (2020-01)', 'kind': 'model_sheets',
        'path': 'GA75-90VSD including VSD+/Service_kits_GA75_110VSD_PLUS_EN_2946211000 (2020-01).xls',
        'sheet_models': {'GA 75VSD+': ['GA 75 VSD+'], 'GA 90-110VSD+': ['GA 90 VSD+', 'GA 110 VSD+']},
        'older': [
            ('GA75-90VSD including VSD+/Service_kits_GA75_110VSD_PLUS_EN_xxxxxxxxxx_v2.xls', '2946 2110 00 draft v2'),
            ('GA75-90VSD including VSD+/Service_kits_GA75_110VSD_PLUS_EN_2946211000.xls', '2946 2110 00 ed00'),
        ],
    },
    {
        'label': '2946 1570 02 ed05 (2022-07)', 'kind': 'model_sheets',
        'path': 'GA55-90 (2012)/2946 1570 02 ed05 GA55_90_VSD_Service_kits _EN (2022-07) (2012 generation).xlsx',
        'skip_sheets': ['9820 9809 00', '1900 5350 69'],  # motor fan table, Neos converter table: not kit lists
        'older': [
            ('GA55-90 (2012)/2946 1570 02 ed05 GA55_90_VSD_Service_kits _EN (2022-06) (2012 generation).xlsx', '2946 1570 02 ed05 (2022-06)'),
            ('GA55-90 (2012)/2946 1570 02 ed04 GA55_90_VSD_Service_kits _EN (2020-01) (2012 generation).xlsx', '2946 1570 02 ed04'),
            ('GA55-90 (2012)/2946 1570 02 ed03 GA55_90_VSD_Service_kits _EN (2019-04) (2012 generation).xlsx', '2946 1570 02 ed03 (2019-04)'),
            ('GA55-90 (2012)/2946 1570 02 ed03 GA55_90_VSD_Service_kits _EN (2012 generation).xlsx', '2946 1570 02 ed03'),
            ('GA55-90 (2012)/2946 1570 02 ed02 Service kits GA55-90&VSD (2012 generation).xlsx', '2946 1570 02 ed02'),
            ('GA55-90 (2012)/2946 1570 01 Service kits GA55-90&VSD (2012 generation).xls', '2946 1570 01'),
            ('GA55-90 (2012)/2946 1570 00 Service kits GA55-90&VSD (2012 generation).xls', '2946 1570 00'),
            ('GA75-90VSD including VSD+/2946 1570 00 Service kits GA55-90&VSD (2012).xls', '2946 1570 00'),
        ],
    },
    # --- 30-90 kW folders (2026-10-05) ---------------------------------------------------------
    {
        # "03 (ed 2017)" adds the sheets for sn > API543165 / API486425 to the 03 .xls
        'label': '2946 1565 03 (ed 2017)', 'kind': 'model_sheets',
        'path': 'GA30+-45/2946 1565 03 (ed 2017) GA30+ - 45+&VSD (2012 generation).xlsx',
        'older': [
            ('GA30+-45/2946 1565 03 Service kits GA30+ - 45+&VSD (2012 generation).xls', '2946 1565 03'),
            ('GA30+-45/2946 1565 02 Service kits GA30+ - 45+&VSD (2012 generation).xls', '2946 1565 02'),
            ('GA30+-45/2946 1565 01 Service kits GA30+ - 45+&VSD (2012 generation).xls', '2946 1565 01'),
            ('GA30+-45/2946 1565 00 Service kits GA30+ - 45+.xls', '2946 1565 00'),
        ],
    },
    {
        'label': '2946 2020 00 (2021-03)', 'kind': 'model_sheets',
        'path': 'GA30+-45/2946 2020 00 Service kits GA30+-45 (2016 generation) ed. 2021-03.xls',
        'title_models': {'GA37 & GA45': ['GA 37', 'GA 45']},
        'older': [
            ('GA30+-45/2946 2020 00 Service kits GA30+-45 (2016 generation).xls', '2946 2020 00'),
        ],
    },
    {
        'label': '2946 2276 00 (2021-08)', 'kind': 'model_sheets',
        'path': 'GA30+-45/2946 2276 00 Service_kits_GA37+45+ (2020 generation) ed 2021-08.xls',
        'kit_sheets': ['1837 0028 00'],  # ed 2020-04: titled "MOTOR OVERHAUL KIT - 3001 1513 06"
        'older': [
            ('GA30+-45/2946 2276 00 Service_kits_GA37+45+ (2020 generation) ed 2020-04.xls', '2946 2276 00 (2020-04)'),
        ],
    },
    {
        'label': '9820 0034 00 Wuxi', 'kind': 'model_sheets',
        'path': 'GA30+-45/9820 0034 00 Service kits GA30+ - 45+-VSD_Wuxi.xls',
        'sheet_models': {'GA 37': ['GA 37']},  # typo in the source: sheet "GA 37" is titled "GA 30+"
    },
    {
        'label': '9820 0034 01 Wuxi', 'kind': 'model_sheets',
        'path': 'GA55-90/9820 0034 01 Service kits GA55-90&VSD_Wuxi.xls',
        'skip_sheets': ['9820 9809 00'],  # motor fan table: not a kit list
    },
    {
        'label': '2946 1194 00 (2010-01)', 'kind': 'model_sheets',
        'path': 'GA37+-75/2946+1194+00+Service+kits+for+GA+30-90 (2010-01).xls',
        # predecessors without a document number: one "x" matrix sheet (see parse_xmatrix)
        'older': [
            ('GA37+-75/Service kits for GA30+-75 Fixe-VSD series (11-2008).xls', 'Fixe-VSD series (11-2008)', 'xmatrix'),
            ('GA37+-75/Service kits for GA30+-75 Fixe-VSD series (2007).xls', 'Fixe-VSD series (2007)', 'xmatrix'),
            ('GA37+-75/Service kits for GA30+-75 Fixe-VSD series.xls', 'Fixe-VSD series (no date)', 'xmatrix'),
        ],
        'xmatrix_models': {  # column header (or kit column prefix) -> models; title "GA 30+ / 37+ / 45+ / 55 / 75 GA 37 VSD / …"
            'GA30+…45+': ['GA 30+', 'GA 37+', 'GA 45+'], 'GA 30+….45': ['GA 30+', 'GA 37+', 'GA 45+'],
            'GA37...45VSD': ['GA 37 VSD', 'GA 45 VSD'], 'GA 37VSD… .45VSD': ['GA 37 VSD', 'GA 45 VSD'],
            'GA55': ['GA 55'], 'GA 55': ['GA 55'], 'GA55VSD': ['GA 55 VSD'], 'GA 55VSD': ['GA 55 VSD'],
            'GA75': ['GA 75'], 'GA 75': ['GA 75'],
        },
    },
    {
        'label': '2946 2019 00 (2020-01)', 'kind': 'model_sheets',
        'path': 'GA37-55VSD including VSD+/Service_kits_GA37_75VSD_PLUS_EN_2946201900 (2016_generation_ed 2020-01).xls',
        'title_models': {'GA 37-45 VSD+': ['GA 37 VSD+', 'GA 45 VSD+'], 'GA 55-75 VSD+': ['GA 55 VSD+', 'GA 75 VSD+']},
        'older': [
            ('GA37-55VSD including VSD+/Service_kits_GA37_75VSD_PLUS_EN_2946201900 (2016_generation_ed 2017-06).xls', '2946 2019 00 (2017-06)'),
            ('GA37-55VSD including VSD+/Service_kits_GA37_75VSD_PLUS_EN_2946201900 (2016_generation_ed 2016-11).xls', '2946 2019 00 (2016-11)'),
        ],
    },
    {
        'label': '2946 1801 00 ed04 (2023-08)', 'kind': 'model_sheets',
        'path': 'GA15-30VSD including VSD+/2946 1801 00 ed04 GA_18_37_VSD_Service_kits_EN (2023-08).xlsx',
        # one sheet for GA18-30 and GA37 (the kit descriptions say which): all five models per row
        'title_models': {'GA 18 - 37 VSD+': ['GA 18 VSD+', 'GA 22 VSD+', 'GA 26 VSD+', 'GA 30 VSD+', 'GA 37 VSD+']},
        # titled "… -3301 1608 06" (all editions); ed00: sheet 2901 2006 56 titled "INstrument - 2901 2006 52"
        'kit_sheets': ['3001 1608 06', '2901 2006 56'],
        'older': [
            ('GA15-30VSD including VSD+/2946 1801 00 ed03 GA_18_37_VSD_Service_kits_EN (2020-01).xlsx', '2946 1801 00 ed03'),
            ('GA15-30VSD including VSD+/2946 1801 00 ed02 GA_18_37_VSD_Service_kits_EN (2019-04).xlsx', '2946 1801 00 ed02 (2019-04)'),
            ('GA15-30VSD including VSD+/2946 1801 00 ed02 GA_18_37_VSD_Service_kits_EN (2018-06).xlsx', '2946 1801 00 ed02 (2018-06)'),
            ('GA15-30VSD including VSD+/2946 1801 00 GA_18_37_VSD_Service_kits_EN (2017-11).xlsx', '2946 1801 00 ed01 (2017-11)'),
            ('GA15-30VSD including VSD+/2946 1801 00 ed00 GA_18_37_VSD_Service_kits_EN.xls', '2946 1801 00 ed00'),
        ],
    },
    {
        'label': '2946 2388 00 ed05 (2023-02)', 'kind': 'model_sheets',
        'path': 'GA15-30VSD including VSD+/2946 2388 00 ed05 GA_22_26_30_37VSDs_Service_kits_EN (2023-02).xlsx',
        'title_models': {'GA 22 - 37 VSDs': ['GA 22 VSDs', 'GA 26 VSDs', 'GA 30 VSDs', 'GA 37 VSDs']},
        'older': [
            ('GA15-30VSD including VSD+/2946 2388 00 ed03 GA_22_26_30_37VSDs_Service_kits_EN (2022-04).xlsx', '2946 2388 00 ed03'),
            ('GA15-30VSD including VSD+/2946 2388 00 ed02 GA_22_26_30_37VSDs_Service_kits_EN (2022-03).xlsx', '2946 2388 00 ed02'),
            ('GA15-30VSD including VSD+/2946 2388 00 ed00 GA_22_26_30_37VSDs_Service_kits_EN (2021-10).xlsx', '2946 2388 00 ed00'),
        ],
    },
    {
        # the Overview of this file says "2946 2410 00"; the label follows the file name
        'label': '2946 2415 00 (2022-06)', 'kind': 'model_sheets',
        'path': 'GA15-30VSD including VSD+/GA_22_37_VSD_Service_kits_EN_ 2946241500 (2022-06).xlsx',
        'title_models': {'GA 22 - 37 VSD': ['GA 22 VSD', 'GA 26 VSD', 'GA 30 VSD', 'GA 37 VSD']},
        # titles copied from 2946 2388 ("… - 1837 0098 30/31"); contents and the model sheet are 1837 0170 10-13
        'kit_sheets': ['1837 0170 10', '1837 0170 11', '1837 0170 12', '1837 0170 13'],
        'older': [
            ('GA15-30VSD including VSD+/GA_22_37_VSD_Service_kits_EN_ 2946241500 (2022-05).xlsx', '2946 2415 00 (2022-05)'),
        ],
    },
]

PN_SPACED = re.compile(r'(?<![\d ])(\d{4}) ?(\d{4}) ?(\d{2})(?![\d])')
PN_ANY = re.compile(r'(?<![\d])(\d{4} \d{4} \d{2}|\d{9,10})(?![\d])')
NOT_IN_KIT = re.compile(r'not\s+(part of|included in)\s+(the\s+)?(\w+\s+)?kit|\bno\s+kit\b', re.I)


def cell(v):
    if v is None:
        return ''
    if isinstance(v, float) and v.is_integer():
        v = int(v)
    if hasattr(v, 'strftime'):
        return v.strftime('%Y-%m-%d')
    return re.sub(r'\s+', ' ', str(v)).strip()


def read_book(path):
    """{sheet: [row cells as str]} — trailing empty cells trimmed, row numbers preserved"""
    out = {}
    if path.lower().endswith('.xls'):
        wb = xlrd.open_workbook(ROOT + path)
        sheets = [(sh.name, [sh.row_values(i) for i in range(sh.nrows)]) for sh in wb.sheets()]
    else:
        wb = openpyxl.load_workbook(ROOT + path, read_only=True, data_only=True)
        sheets = [(ws.title, ws.iter_rows(values_only=True)) for ws in wb.worksheets]
    for name, rows in sheets:
        rr = []
        for r in rows:
            c = [cell(v) for v in r]
            while c and not c[-1]:
                c.pop()
            rr.append(c)
        out[name] = rr
    return out


def pn(s):
    """one cell -> 'NNNN NNNN NN' (numbers stored as numbers lose the leading zero)"""
    s = (s or '').strip()
    if re.fullmatch(r'\d{9,10}', s):
        s = s.zfill(10)
        return f'{s[:4]} {s[4:8]} {s[8:]}'
    m = re.fullmatch(r'(\d{4}) ?(\d{4}) ?(\d{2})', s)
    return ' '.join(m.groups()) if m else None


def pns_in(text):
    out = []
    for m in PN_ANY.finditer(text or ''):
        p = pn(m.group(1).replace(' ', '') if ' ' not in m.group(1) else m.group(1))
        if p and p not in out:
            out.append(p)
    return out


def qty_of(s):
    s = (s or '').strip()
    return int(s) if re.fullmatch(r'\d{1,3}', s) else None


def model_name(unit, cooling):
    """'GA110VSD' + 'Water cooled' -> 'GA 110 W VSD'; returns (model, variant note) or (None, None)"""
    m = re.match(r'^(?:MAS\s+)?GA\s?(\d{2,3})(\+)?\s*(VSD\+?)?\s*(.*)$', unit.strip(), re.I)
    if not m:
        return None, None
    num, plus, vsd, rest = m.groups()
    model = f'GA {num}{plus or ""}'
    if (cooling or '').lower().startswith('water'):
        model += ' W'
    if vsd:
        model += ' ' + vsd.upper()
    return model, rest.strip() or None


def is_vsd(model):
    return 'VSD' in model


def check_model(m):
    got = normalize(m)
    if got != [m]:
        raise ValueError(f'normalize({m!r}) = {got}')
    return m


def model_groups(models):
    """model strings for a set of models such that normalize() gives exactly this set:
    one list per group of the same suffix ('', '+', ' W', ' VSD', ' W VSD+' …), split further if needed"""
    models = sorted(set(models), key=lambda m: (re.sub(r'^GA \d+', '', m), int(re.search(r'\d+', m).group())))
    whole = ', '.join(models)
    if sorted(normalize(whole)) == sorted(models):
        return [whole]
    out = []
    by_sfx = collections.defaultdict(list)
    for m in models:
        by_sfx[re.sub(r'^GA \d+', '', m)].append(m)
    for grp in by_sfx.values():
        s = ', '.join(grp)
        if sorted(normalize(s)) == sorted(grp):
            out.append(s)
        else:
            out += [check_model(m) for m in grp]
    return out


# ---------------------------------------------------------------------------------------------
# kit sheets (all documents): blocks "title row(s) / header row / data rows"
def header_map(r):
    low = [c.lower() for c in r]
    if not any(c.startswith(('designation', 'description')) for c in low):
        return None
    if not any('qty' == c or c.startswith('qty') for c in low):
        return None
    col = {}
    for i, c in enumerate(low):
        if c.startswith(('part', 'itemnumber')) and 'pn' not in col:
            col['pn'] = i
        elif c.startswith(('designation', 'description')) and 'name' not in col:
            col['name'] = i
        elif c.startswith('qty') and 'qty' not in col:
            col['qty'] = i
        elif c in ('bubnr.', 'bubnr', 'nr', 'nr.', 'pos', 'ref no', 'ref', 'item') and 'ref' not in col:
            col['ref'] = i
        elif c.startswith('content') and 'content' not in col:
            col['content'] = i
        elif c.startswith(('order nr', 'order no')):
            return None  # model sheet section, not a kit list
    return col if 'name' in col else None


def parse_kit_sheets(book, skip, kit_sheets=()):
    """-> blocks: dict(sheet, title, kits[list pn], kind 'kit'|'not_in_kit'|'list', note, rows[...])"""
    blocks = []
    for sheet, rows in book.items():
        if sheet in skip or re.match(r'(overview|overlap|maintenance actions|blank|ga \d)', sheet.strip(), re.I):
            continue
        prev_kits = []
        i = 0
        while i < len(rows):
            col = header_map(rows[i]) if rows[i] else None
            if col is None:
                i += 1
                continue
            # title: nearest non-empty rows above (max 2), not a header, not data
            title_rows = []
            for j in range(i - 1, max(-1, i - 3), -1):
                if rows[j] and any(rows[j]):
                    if header_map(rows[j]) or re.match(r'^\d+$', rows[j][0] or ''):
                        break
                    title_rows.insert(0, rows[j])
                elif title_rows:
                    break
            title_cells = [c for r in title_rows for c in r if c and c.lower() != 'overview']
            title = ' | '.join(title_cells)
            # kit numbers: the name cell and cells holding only a number; "Superseeded to …" stays a note
            kits = []
            for ci_, c in enumerate(title_cells):
                if ci_ == 0 or pn(c) or re.fullmatch(r'PN\s*[\d ]+', c):
                    kits += [x for x in pns_in(c) if x not in kits]
            sheet_digits = re.sub(r'\s', '', sheet)
            if not kits and not prev_kits and re.fullmatch(r'\d{10}', sheet_digits) and not NOT_IN_KIT.search(title):
                kits = [pn(sheet_digits)]  # typo in the title ("2901 990022", "22901 9201 10"): sheet name is the kit
            if sheet in kit_sheets:  # title has a wrong number (typo / copied from another kit): sheet name is the kit
                kits = [pn(sheet_digits)]
            note = None
            if NOT_IN_KIT.search(title):
                kind, kits = 'not_in_kit', (kits or prev_kits)
            elif kits:
                kind = 'kit'
            else:
                kind = 'list'
            first = title_cells[0] if title_cells else sheet
            name = re.sub(r'\s*[-–:]?\s*(PN\s*)?(\d{4} ?\d{4} ?\d{2}|\d{10})(\s*/\s*(\d{4} ?\d{4} ?\d{2}|\d{2}))*\s*$', '', first).strip(' -–:|')
            name = re.sub(r'\s*[-–]\s*\d[\d ]{7,}$', '', name)  # number with a typo at the end of the title
            rest = [c for c in title_cells[1:] if not pn(c) and not re.fullmatch(r'PN\s*[\d ]+', c)]
            if rest:
                note = '; '.join(rest)
            data = []
            k = i + 1
            while k < len(rows):
                r = rows[k]
                if not r or not any(r):
                    break
                if header_map(r):
                    break
                g = lambda key: (r[col[key]] if key in col and col[key] < len(r) else '').strip()
                nm, p_raw, q = g('name'), g('pn'), g('qty')
                if re.match(r'^(instruction|notes?\b|parts drawing|\*|note)', (r[0] or nm).lower()):
                    break
                p = pn(p_raw)
                qq = qty_of(q)
                if (nm or p) and (p or qq is not None) and not nm.endswith(':') and qq != 0:
                    data.append({'ref': g('ref') or None, 'pn': p, 'name': nm or None, 'qty': qq,
                                 'content': g('content') or None, 'row': k + 1})
                k += 1
            if kind == 'kit':
                prev_kits = kits
            blocks.append({'sheet': sheet, 'title': title, 'name': name or None, 'kits': kits,
                           'kind': kind, 'note': note, 'rows': data, 'row': i + 1})
            i = k
    return blocks


# ---------------------------------------------------------------------------------------------
# matrix sheets ("Overview units"): row = unit variant, columns = part / kit per type
VARIANT_COLS = ('pressure', 'frequency', 'electrical approval', 'elec approv', 'hd filter', 'id unit', 'voltage')


def parse_matrix(rows, all_models, sheet_names=()):
    """-> items: dict(pn, header, model, variant, row); a cell naming another sheet ("Overhaul FS")
    gives an item with pn None and 'sheet_ref' set"""
    h = next((i for i, r in enumerate(rows) if r and r[0].strip().lower().startswith('ga unit')), None)
    if h is None:
        return []
    hdr = [c.strip() for c in rows[h]]
    low = [c.lower() for c in hdr]
    cool = next((i for i, c in enumerate(low) if c.startswith('cooling')), None)
    var_cols = [i for i, c in enumerate(low) if c.startswith(VARIANT_COLS)]
    items = []
    for ri in range(h + 1, len(rows)):
        r = rows[ri]
        if not r or not r[0]:
            continue
        unit = r[0].strip()
        cooling = r[cool] if cool is not None and cool < len(r) else ''
        if unit.upper() == 'ALL' or re.match(r'^GA\s?\d+\+?\s*-\s*\d+', unit):
            water = cooling.lower().startswith('water')
            air = cooling.lower().startswith('air')
            models = [m for m in all_models if (' W' in m) == water or not (water or air)]
            note = 'all units' if unit.upper() == 'ALL' else unit
        else:
            model, note = model_name(unit, cooling)
            if not model:
                continue  # legend rows below the table
            models = [check_model(model)]
        parts = [f'{hdr[i]} {r[i]}'.strip() for i in var_cols if i < len(r) and r[i] and r[i].lower() not in ('no', 'all')]
        variant = ', '.join(([note] if note else []) + parts)
        for ci in range(1, len(r)):
            if ci in var_cols or ci == cool or not r[ci] or ci >= len(hdr):
                continue
            found = pns_in(r[ci])
            for p in found:
                for m in models:
                    items.append({'pn': p, 'header': hdr[ci] or f'col{ci + 1}', 'model': m,
                                  'variant': variant, 'row': ri + 1})
            if not found and r[ci].strip() in sheet_names:
                for m in models:
                    items.append({'pn': None, 'sheet_ref': r[ci].strip(), 'header': hdr[ci], 'model': m,
                                  'variant': variant, 'row': ri + 1})
    return items


def matrix_models(book, sheets):
    out = set()
    for s in sheets:
        if s in book:
            for it in parse_matrix(book[s], []):
                out.add(it['model'])
    return sorted(out)


# ---------------------------------------------------------------------------------------------
# model sheets (2946 1570 / 2110): one sheet per model, sections "Description | Order Nr | Comment | Interval"
def lstrip_cols(rows):
    """drop leading columns that are empty in every row (2946 2415: the table starts in column B)"""
    while any(rows) and all(not r or not r[0] for r in rows):
        rows = [r[1:] for r in rows]
    return rows


def sheet_models(doc, name, title):
    """models of a model sheet: by sheet name, by title (ranges like "GA 18 - 37 VSD+"), else the title itself"""
    ms = doc.get('sheet_models', {}).get(name) or doc.get('title_models', {}).get(title.strip())
    if ms:
        return [check_model(m) for m in ms]
    got = normalize(title)  # "GA37+" -> "GA 37+"
    if len(got) != 1:
        raise ValueError(f'sheet {name!r}: title {title!r} -> {got}; add sheet_models / title_models')
    return [check_model(got[0])]


def parse_model_sheets(book, doc):
    sheets = []
    for name, rows in book.items():
        rows = lstrip_cols(rows)
        title = next((r[0] for r in rows[:3] if r and r[0]), '')
        ser = next((r[0] for r in rows[:5] if r and r[0].lower().startswith('serial')), '')
        if not ser or not title.upper().startswith('GA'):
            continue
        models = sheet_models(doc, name, title)
        # WUX = Wuxi serial numbers; a bare number is API (2946 1194: "Serial Nr: > 650000")
        m = re.search(r'(API|APF|WUX)\s?(\d{3})\s?(\d{3})', ser) or re.search(r'()(\d{3})\s?(\d{3})', ser)
        sf = f'{m.group(1) or "API"} {m.group(2)} {m.group(3)}' if m else None
        items, section, hdr, last_desc = [], None, None, None
        for ri, r in enumerate(rows):
            if not r or not any(r):
                continue
            low = [c.lower() for c in r]
            if low[0].startswith('description') and any(c.startswith('order nr') for c in low):
                hdr = {k: next(i for i, c in enumerate(low) if c.startswith(k))
                       for k in ('description', 'order nr', 'comment', 'interval') if any(c.startswith(k) for c in low)}
                continue
            if len(r) == 1 and r[0].isupper() and not pn(r[0]):
                section, hdr = r[0], None
                continue
            if hdr is None:
                continue
            g = lambda k: (r[hdr[k]] if k in hdr and hdr[k] < len(r) else '').strip()
            d, p = g('description'), pn(g('order nr'))
            if d:
                last_desc = d
            if not p:
                continue
            interval, comment = g('interval') or None, g('comment') or None
            if interval and pn(interval):  # an instruction number in the Interval column
                comment, interval = '; '.join(x for x in (comment, f'instruction {pn(interval)}') if x), None
            items.append({'pn': p, 'name': d or last_desc, 'comment': comment,
                          'interval': interval, 'section': section, 'row': ri + 1})
        sheets.append({'sheet': name, 'models': models, 'serial_from': sf, 'cond': ser, 'items': items})
    # serial_to = next sheet of the same model(s)
    by_model = collections.defaultdict(list)
    for s in sheets:
        by_model[tuple(s['models'])].append(s)
    for grp in by_model.values():
        grp.sort(key=lambda s: s['serial_from'] or '')
        for a, b in zip(grp, grp[1:]):
            a['serial_to'] = b['serial_from']
        grp[-1]['serial_to'] = None
    return sheets


# ---------------------------------------------------------------------------------------------
# "x" matrix (Fixe-VSD series 2007-2008, no document number, older editions of 2946 1194 only):
# one sheet, header "… | GA30+…45+ | GA37...45VSD | … | Service kits | Item nr. | Comments | Service Intervals |
# GA 30+….45 2901 1628 00 | …": an "x" under a model column = item valid for it; the trailing columns are
# preventive maintenance kits (prefix = models, number = kit) with the qty of each item in the kit
def build_rows_xmatrix(doc, label, book):
    src = f'Excel service kits {label}'
    cond = 'older edition without serial numbers'
    xm = doc['xmatrix_models']
    rows = []

    def emit(models, base):
        for g in model_groups(models):
            rows.append(dict(base, model=g, serial_from=None, serial_to=None))

    for sheet, rr in book.items():
        h = next((i for i, r in enumerate(rr) if any(c.lower().startswith('item nr') for c in r)), None)
        if h is None:
            continue
        hdr = rr[h]
        low = [c.lower() for c in hdr]
        c_name = next(i for i, c in enumerate(low) if c.startswith('service kits'))
        c_pn = next(i for i, c in enumerate(low) if c.startswith('item nr'))
        c_com = next((i for i, c in enumerate(low) if c.startswith('comment')), None)
        c_int = next((i for i, c in enumerate(low) if c.startswith('service interval')), None)
        mcols = {i: xm[c] for i, c in enumerate(hdr[:c_name]) if c}
        kcols = {}
        for i in range(c_pn + 1, len(hdr)):
            k = pns_in(hdr[i])
            if k and i not in (c_com, c_int):
                prefix = hdr[i][:hdr[i].find(k[0][:4])].strip()
                kcols[i] = (k[0], xm[prefix])
        kit_name = next((c for r in rr[:h] for c in r if 'maintenance kit' in c.lower()), 'Preventive maintenance kit')
        kit_name = re.sub(r'\s*KIT$', ' kit', kit_name.strip())
        for i, (k, ms) in kcols.items():
            emit(ms, {'kind': 'kit', 'ref': None, 'part_number': k, 'part_name': kit_name, 'qty': None, 'is_kit': True,
                      'remarks': f'{src}; {sheet} / {hdr[i]}; sn: {cond}'})
        section = None
        for ri in range(h + 1, len(rr)):
            r = rr[ri]
            g = lambda i: (r[i] if i is not None and i < len(r) else '').strip()
            if g(1):
                section = g(1)
            p = pn(g(c_pn))
            models = [m for i, ms in mcols.items() if g(i).lower() == 'x' for m in ms]
            if not p or not models:
                continue  # "ASL PN", "First Serial Number assembly" rows below the table
            name = g(c_name) or None
            extra = '; '.join(x for x in (g(c_com), g(c_int) and f'interval {g(c_int)}') if x)
            emit(models, {'kind': 'matrix', 'ref': None, 'part_number': p, 'part_name': name, 'qty': None,
                          'is_kit': bool(re.search(r'\bkits?\b', name or '', re.I)) or p.startswith('29'),
                          'remarks': f'{src}; {sheet} / {section or ""}; {extra}; sn: {cond}'.replace(' / ;', ';')})
            for i, (k, ms) in kcols.items():
                q = qty_of(g(i))
                if q:
                    emit(ms, {'kind': 'component', 'ref': None, 'part_number': p, 'part_name': name, 'qty': q,
                              'is_kit': False, 'remarks': f'{src}; [{sheet}]; component of kit {k}'})
    return rows


# ---------------------------------------------------------------------------------------------
def merge_ranges(appl):
    """pn -> {(model, from, to): info}: join contiguous serial ranges of the same pn and model
    ((None, A) + (A, B) -> (None, B)); info sets / lists are united, conditions concatenated"""
    for p, d in appl.items():
        changed = True
        while changed:
            changed = False
            for (m, f, t) in sorted(d, key=lambda k: (k[0], k[1] or '')):
                nxt = next(((m2, f2, t2) for (m2, f2, t2) in d if m2 == m and t is not None and f2 == t), None)
                if nxt:
                    a, b = d.pop((m, f, t)), d.pop(nxt)
                    for k, v in b.items():
                        if isinstance(v, set):
                            a[k] = a[k] | v
                        elif isinstance(v, list):
                            a[k] = a[k] + v
                        elif k in ('cond', 'sheet') and v != a[k]:
                            a[k] = f'{a[k]} + {v}'
                    d[(m, f, nxt[2])] = a
                    changed = True
                    break


def _contains(a, b):
    """serial range a=(from, to) contains b (None = open end)"""
    return (a[0] is None or (b[0] is not None and a[0] <= b[0])) and (a[1] is None or (b[1] is not None and b[1] <= a[1]))


def reduce_scope(scope, whole=False):
    """per model drop ranges contained in another one; whole=True: one outer range per model"""
    by_m = collections.defaultdict(set)
    for m, f, t in scope:
        by_m[m].add((f, t))
    out = set()
    for m, rs in by_m.items():
        if whole:
            fs, ts = [f for f, _ in rs], [t for _, t in rs]
            out.add((m, None if None in fs else min(fs), None if None in ts else max(ts)))
            continue
        for r in rs:
            if not any(o != r and _contains(o, r) for o in rs):
                out.add((m,) + r)
    return out


def build_rows(doc, path, label, book, matrix_cfg, superseded_of=None):
    """-> list of row dicts for atlas_parts_catalog (without source_file id)"""
    src = f'Excel service kits {label}'
    blocks = parse_kit_sheets(book, set(doc.get('skip_sheets', [])), set(doc.get('kit_sheets', [])))
    kit_title = {}
    for b in blocks:
        if b['kind'] == 'kit':
            for k in b['kits']:
                kit_title.setdefault(k, b['name'])
    rows = []

    # applicability: pn -> {(model, serial_from, serial_to): info}
    appl = collections.defaultdict(dict)
    sheet_scope = collections.defaultdict(set)  # sheet named in a matrix cell -> (model, from, to)
    if doc['kind'] == 'matrix':
        cfg_sheets = [s for s in matrix_cfg if s in book]
        all_models = matrix_models(book, [s for s in cfg_sheets if matrix_cfg[s] != 'all'])
        for s in cfg_sheets:
            cfg = matrix_cfg[s]
            for it in parse_matrix(book[s], all_models, set(book)):
                if cfg == 'all':
                    rng = (None, None, 'all serial numbers of this document')
                else:
                    rng = cfg['vsd' if is_vsd(it['model']) else 'fixed']
                key = (it['model'], rng[0], rng[1])
                if it['pn'] is None:
                    sheet_scope[it['sheet_ref']].add(key)
                    continue
                a = appl[it['pn']].setdefault(key, {'headers': set(), 'variants': set(), 'cond': rng[2], 'sheet': s})
                a['headers'].add(it['header'])
                a['variants'].add(it['variant'])
        merge_ranges(appl)
        variants_of_model = collections.defaultdict(set)
        for p, d in appl.items():
            for (m, f, t), a in d.items():
                variants_of_model[(m, f, t)] |= a['variants']
        for p, d in appl.items():
            for (m, f, t), a in sorted(d.items(), key=lambda x: (x[0][0], x[0][1] or '')):
                header = sorted(a['headers'])[0]
                kit = p in kit_title or 'kit' in header.lower() or p.startswith(('2901', '2906', '1837 00'))
                name = kit_title.get(p) or header
                if kit and not re.search(r'\bkits?\b', name, re.I):
                    name += ' kit'
                vs = a['variants']
                vtxt = 'all variants' if vs == variants_of_model[(m, f, t)] else '; '.join(sorted(vs))
                rows.append({'kind': 'matrix', 'model': m, 'serial_from': f, 'serial_to': t, 'ref': None,
                             'part_number': p, 'part_name': name, 'qty': None, 'is_kit': kit,
                             'remarks': f"{src}; {a['sheet']} / {', '.join(sorted(a['headers']))}; {vtxt}; sn: {a['cond']}"})
    else:
        for s in parse_model_sheets(book, doc):
            for it in s['items']:
                for m in s['models']:
                    key = (m, s['serial_from'], s.get('serial_to'))
                    a = appl[it['pn']].setdefault(key, {'items': [], 'cond': s['cond'], 'sheet': s['sheet']})
                    a['items'].append(it)
        merge_ranges(appl)
        for p, d in appl.items():
            for (m, f, t), a in sorted(d.items(), key=lambda x: (x[0][0], x[0][1] or '')):
                it = a['items'][0]
                kit = p in kit_title or bool(re.search(r'\bkits?\b', it['name'] or '', re.I))
                name = it['name'] or kit_title.get(p)
                if kit and not re.search(r'\bkits?\b', name or '', re.I):
                    name = (name or kit_title.get(p) or 'service') + ' kit'
                extra = '; '.join(x for x in (it['comment'], it['interval'] and f"interval {it['interval']}") if x)
                rows.append({'kind': 'matrix', 'model': m, 'serial_from': f, 'serial_to': t, 'ref': None,
                             'part_number': p, 'part_name': name, 'qty': None, 'is_kit': kit,
                             'remarks': f"{src}; {a['sheet']} / {it['section'] or ''}; {extra}; sn: {a['cond']}".replace(' / ;', ';')})

    # kit contents: models of a kit = where it is listed + models of kits that contain it
    kit_models = {p: set(d.keys()) for p, d in appl.items()}
    parents = collections.defaultdict(set)
    for b in blocks:
        if b['kind'] == 'kit':
            for r in b['rows']:
                if r['pn']:
                    for k in b['kits']:
                        parents[r['pn']].add(k)
    changed = True
    while changed:
        changed = False
        for child, ps in parents.items():
            for par in ps:
                add = kit_models.get(par, set()) - kit_models.get(child, set())
                if add:
                    kit_models.setdefault(child, set()).update(add)
                    changed = True
    doc_scope = reduce_scope(set(k for d in appl.values() for k in d.keys()), whole=True)

    def scopes(kits):
        """(model, from, to) set for these kits; fallback = whole document"""
        sc = set()
        for k in kits:
            sc |= kit_models.get(k, set())
        return (reduce_scope(sc), False) if sc else (doc_scope, True)

    def emit_grouped(scope, base):
        by_rng = collections.defaultdict(set)
        for m, f, t in scope:
            by_rng[(f, t)].add(m)
        for (f, t), ms in sorted(by_rng.items(), key=lambda x: (x[0][0] or '', x[0][1] or '')):
            for g in model_groups(ms):
                rows.append(dict(base, model=g, serial_from=f, serial_to=t))

    kits_with_matrix_row = {r['part_number'] for r in rows if r['kind'] == 'matrix'}
    for b in blocks:
        scope, fallback = scopes(b['kits'])
        if fallback and b['sheet'] in sheet_scope:  # e.g. "Overhaul FS" referenced from the matrix
            scope, fallback = sheet_scope[b['sheet']], False
        fb = '; models: whole document (kit not in overview)' if fallback else ''
        if b['kind'] == 'kit':
            for k in b['kits']:
                if k in kits_with_matrix_row:
                    continue
                name = b['name'] or 'service'
                if not re.search(r'\bkits?\b', name, re.I):
                    name += ' kit'
                emit_grouped(scopes([k])[0], {'kind': 'kit', 'ref': None, 'part_number': k, 'part_name': name,
                                             'qty': None, 'is_kit': True,
                                             'remarks': f"{src}; [{b['sheet']}]{'; ' + b['note'] if b['note'] else ''}{fb}"})
                kits_with_matrix_row.add(k)
        if b['kind'] == 'kit':
            rem = f"component of kit {' / '.join(b['kits'])}"
        elif b['kind'] == 'not_in_kit':
            rem = f"not included in kit {' / '.join(b['kits'])}; order separately" if b['kits'] else 'not included in kit; order separately'
        else:
            rem = f'listed under "{b["title"][:80]}" (no kit number)'
        for r in b['rows']:
            extra = '; '.join(x for x in (r['content'] and f"location: {r['content']}", b['note'] if b['kind'] != 'kit' else None) if x)
            emit_grouped(scope, {'kind': 'component' if b['kind'] == 'kit' else b['kind'], 'ref': r['ref'],
                                 'part_number': r['pn'], 'part_name': r['name'], 'qty': r['qty'], 'is_kit': False,
                                 'remarks': f"{src}; [{b['sheet']}]; {rem}{'; ' + extra if extra else ''}{fb}"})
    return rows, blocks


def dedupe(rows):
    seen, out = set(), []
    for r in rows:
        k = (r['model'], r['serial_from'], r['serial_to'], r['ref'], r['part_number'], r['part_name'], r['qty'],
             r['is_kit'], r['remarks'])
        if k not in seen:
            seen.add(k)
            out.append(r)
    return out


def load_doc(doc):
    book = read_book(doc['path'])
    rows, blocks = build_rows(doc, doc['path'], doc['label'], book, doc.get('matrix', {}))
    rows = dedupe(rows)
    latest_pns = {r['part_number'] for r in rows if r['part_number']}
    # every PN-looking cell of the latest edition, to avoid flagging moved-but-present numbers
    for sh, rr in book.items():
        for r in rr:
            for c in r:
                latest_pns.update(pns_in(c))
    sup, sup_seen, old_stats = [], set(), []
    for path, label, *fmt in doc.get('older', []):
        try:
            ob = read_book(path)
            if fmt == ['xmatrix']:
                orows = build_rows_xmatrix(doc, label, ob)
            else:
                ocfg = dict(doc.get('matrix', {}))
                ocfg.update({k: v for k, v in doc.get('older_matrix', {}).items() if k in ob})
                orows, _ = build_rows(doc, path, label, ob, ocfg)
        except Exception as e:  # report, do not stop the run
            old_stats.append((label, path, f'ERROR {e!r}'[:200]))
            continue
        n = 0
        for r in orows:
            p = r['part_number']
            if not p or p in latest_pns:
                continue
            key = (p, r['model'], r['part_name'], r['qty'])
            if key in sup_seen:
                continue
            sup_seen.add(key)
            r = dict(r, kind='superseded', path=path,
                     remarks=f"superseded: not in {doc['label']}; " + r['remarks'])
            sup.append(r)
            n += 1
        old_stats.append((label, path, n))
    for r in rows:
        r['path'] = doc['path']
    return rows + sup, blocks, old_stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--apply', action='store_true', help='write to the database (default: dry run)')
    ap.add_argument('--only', nargs='*', default=[])
    ap.add_argument('--report', default=None, help='dry run: dump all rows as JSON here')
    args = ap.parse_args()
    docs = [d for d in DOCS if not args.only or any(s in d['label'] for s in args.only)]

    all_rows, stats = [], []
    for d in docs:
        rows, blocks, old = load_doc(d)
        all_rows += rows
        stats.append((d, rows, blocks, old))
        c = collections.Counter(r['kind'] for r in rows)
        print(f"{d['label']:30} rows {len(rows):5}  kits {sum(r['is_kit'] for r in rows):4}  " +
              '  '.join(f'{k} {v}' for k, v in sorted(c.items())), flush=True)
        for label, path, n in old:
            print(f"    older {label:30} superseded rows: {n}")
    if args.report:
        with open(args.report, 'w') as f:
            json.dump([{k: v for k, v in r.items()} for r in all_rows], f, ensure_ascii=False, indent=0)
    if not args.apply:
        print('\nDRY RUN: nothing written')
        return

    import psycopg2
    from psycopg2.extras import execute_values
    # Git: подключение из переменных .env (PG_*), было — чтение /opt/postgres/.env на старом сервере
    conn = psycopg2.connect(host=os.environ.get('PG_HOST', '127.0.0.1'), port=int(os.environ.get('PG_PORT', '5432')),
                            dbname=os.environ['PG_DB'], user=os.environ['PG_USER'],
                            password=os.environ['PG_PASSWORD'])
    cur = conn.cursor()
    cur.execute("SET LOCAL lock_timeout = '5s'")
    paths = sorted({ROOT + r['path'] for r in all_rows})
    cur.execute("SELECT full_path, id FROM manuals_inventory WHERE full_path = ANY(%s)", (paths,))
    ids = dict(cur.fetchall())
    missing = [p for p in paths if p not in ids]
    if missing:
        raise SystemExit(f'not in manuals_inventory: {missing}')
    cur.execute("DELETE FROM atlas_parts_catalog WHERE source_file = ANY(%s)", (list(ids.values()),))
    print(f'deleted old rows: {cur.rowcount}')
    execute_values(cur, """INSERT INTO atlas_parts_catalog
        (source_file, model, serial_from, serial_to, source_page, ref, part_number, part_name, qty, is_kit, remarks)
        VALUES %s""",
        [(ids[ROOT + r['path']], r['model'], r['serial_from'], r['serial_to'], None, r['ref'], r['part_number'],
          r['part_name'], r['qty'], r['is_kit'], r['remarks']) for r in all_rows], page_size=1000)
    conn.commit()
    print(f'inserted rows: {len(all_rows)}')
    conn.close()


if __name__ == '__main__':
    main()
