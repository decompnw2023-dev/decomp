const f = $('Настройки — коды полей Bitrix').first().json;
const src = $('Получить данные заявки').first().json.result.item;
const plate = $('Разбор шильды').isExecuted ? ($('Разбор шильды').first().json.plate || {}) : null;

const flat = s => String(s || '').toUpperCase().replace(/[^A-Z0-9А-ЯЁ+]/g, '');

// Данные с шильды главнее текста заявки
const override = {};
const notes = [];
if (plate && plate.readable) {
  const pairs = [['brand', f.field_brand, 'Бренд'], ['model', f.field_model, 'Модель'], ['serial', f.field_serial, 'Серийный номер']];
  for (const [k, code, label] of pairs) {
    const pv = plate[k] ? String(plate[k]).trim() : '';
    if (!pv) continue;
    const tv = String(src[code] || '').trim();
    if (tv && flat(tv) !== flat(pv)) {
      // Модель в заявке точнее (например, «GA45FF», а на шильде «GA45») — оставляем заявку
      if (k === 'model' && flat(tv).startsWith(flat(pv))) {
        notes.push(`${label}: в заявке «${tv}», на шильде «${pv}», взята модель из заявки (она подробнее).`);
        continue;
      }
      // Серийный номер отличается одним символом — скорее ошибка чтения фото
      if (k === 'serial' && flat(tv).length === flat(pv).length &&
          [...flat(tv)].filter((c, i) => c !== flat(pv)[i]).length === 1) {
        notes.push(`Серийный номер: на шильде читается как «${pv}», в заявке «${tv}» — отличие в одном символе, похоже на ошибку чтения фото; оставлен номер из заявки, сверьте.`);
        continue;
      }
      notes.push(`${label}: в заявке «${tv}», на шильде «${pv}», взято с шильды.`);
    }
    override[code] = pv;
  }
  const extra = [];
  if (plate.year) extra.push('год ' + plate.year);
  if (plate.pressure_bar) extra.push('давление ' + plate.pressure_bar + ' бар');
  if (plate.power_kw) extra.push('мощность ' + plate.power_kw + ' кВт');
  if (plate.capacity) extra.push('производительность ' + plate.capacity);
  notes.unshift('С шильды распознано: ' +
    [plate.brand, plate.model, plate.serial && 'сер. № ' + plate.serial].filter(Boolean).join(', ') +
    (extra.length ? '; ' + extra.join(', ') : '') + '.');
} else if (plate) {
  notes.push('Фото шильды приложено, но не распознано' + (plate.notes ? ': ' + plate.notes : '') + '. Использованы данные из заявки.');
}
const item = { ...src, ...override };

const brand = String(item[f.field_brand] || '').trim();
const modelRaw = String(item[f.field_model] || '').toUpperCase();
const serialRaw = String(item[f.field_serial] || '').toUpperCase().replace(/[^A-Z0-9]/g, '');
const desc = String(item[f.field_description] || '').toLowerCase();
const pnField = String(item[f.field_part_number] || '');

const isAtlas = !brand || /atlas|copco|копко|атлас|^ac$/i.test(brand);

let modelNorm = '';
const mm = modelRaw.match(/GA\s?(\d{2,3})(?!\d)([CL])?\s?(P\b|\+)?\s?(W\b)?\s?(VSDS\b|VSD\+?|VP\b)?/);
const mm4 = modelRaw.match(/GA\s?(\d{4})(?!\d)/);   // старые модели GA1107…GA1410 — отдельные, не GA 110/111
if (isAtlas && mm4) {
  modelNorm = 'GA ' + mm4[1];
} else if (isAtlas && mm) {
  modelNorm = 'GA ' + mm[1] + (mm[2] || '') + (mm[3] ? '+' : '') + (mm[4] ? ' W' : '')
            + (mm[5] ? ' ' + (mm[5] === 'VP' ? 'VSD+' : mm[5] === 'VSDS' ? 'VSDs' : mm[5]) : '');
}
const modelKey = modelRaw.replace(/[^A-Z0-9А-ЯЁ]/g, '');

let serialPrefix = '', serialNum = 0, serialFull = '';
const sm = serialRaw.match(/^([A-Z]{3})(\d{6})$/);
if (sm) { serialPrefix = sm[1]; serialNum = parseInt(sm[2], 10); serialFull = serialRaw; }

// Тип детали: шаблон для мануалов (англ.) и для истории (рус. + англ.)
const dict = [
  [/масл\S*\s+фильтр|фильтр\S*\s+масл|oil\s*filter|filter\s*oil/, 'oil.?filter|filter,? ?oil', '(oil.?filter|filter,? ?oil|масл\\S*\\s*фильтр|фильтр\\S*\\s*масл)'],
  [/воздуш\S*\s+фильтр|фильтр\S*\s+воздуш|air\s*filter|filter\s*air/, 'air.?filter|filter,? ?air', '(air.?filter|filter,? ?air|возд\\S*\\s*фильтр|фильтр\\S*\\s*возд|возд\\.?\\s?ф)'],
  [/сепаратор|маслоотделител|separator|seperator/, 'sep[ae]rator', '(sep[ae]r|сепарат|маслоотдел)'],
  [/термостат|thermostat/, 'thermostat', '(thermostat|термостат)'],
  [/подшипник|bearing/, 'bearing', '(bearing|подшип)'],
  [/ремень|ремн|belt/, 'belt', '(belt|ремен|ремн)'],
  [/клапан|valve|mpv|кмд/, 'valve', '(valve|клапан)'],
  [/прокладк|уплотнен|кольц|gasket|o-ring|seal/, 'gasket|o-ring|seal', '(gasket|o-ring|seal|прокладк|уплотн|кольц)'],
  [/муфт|coupling/, 'coupling', '(coupling|муфт)'],
  [/вентилятор|fan/, 'fan', '(fan|вентилят)'],
  [/датчик|sensor|transducer/, 'sensor|transducer', '(sensor|transducer|датчик)'],
  [/фильтр|filter/, 'filter', '(filter|фильтр)'],
];
function classify(text) {
  const d = String(text || '').toLowerCase();
  let rx = '', hrx = '';
  for (const [re, r1, r2] of dict) { if (re.test(d)) { rx = r1; hrx = r2; break; } }
  const wantKit = /набор|комплект|\bкит|\bkit|\bто\b|\bто\s*-?\s*\d|сервисн|техобслуж|обслуживан/i.test(d);
  const hm = d.match(/(?:^|[^\d])(2000|3000|4000|6000|8000|12000|16000|20000|24000|32000|40000|48000)(?!\d)/);
  const hours = hm ? hm[1] : '';
  if (!rx && wantKit) { rx = 'kit'; hrx = '(kit|комплект|набор|сервис|\\bто\\s*-?\\d)'; }
  return { rx, hrx, want_kit: wantKit, hours };
}
function findPns(text) {
  const out = [];
  const add = x => {
    const n = String(x).toUpperCase().replace(/[^A-Z0-9]/g, '');
    if (n.length >= 6 && n !== serialFull && n !== modelKey && !out.includes(n)) out.push(n);
  };
  const t = String(text || '');
  (t.match(/\b\d{4}[\s-]?\d{4}[\s-]?\d{2}\b/g) || []).forEach(add);        // формат Atlas Copco
  (t.match(/\b\d\.\d{4}\.\d{1,2}\b/g) || []).forEach(add);                // формат Kaeser
  (t.toUpperCase().match(/\b[A-Z]{1,3}\d{5,}[A-Z0-9]*\b/g) || []).forEach(add); // вида P550425
  return out;
}

// ----- Список деталей: строки, «;» или «,» в описании + номера из поля «Номер детали» -----
const qtyOnly = /^(\d{1,4})\s*(шт|штук|pcs|ед)\.?$/i;
const qtyIn = /[\s,–—-]*(\d{1,4})\s*(шт|штук|pcs|ед)\.?/i;
const rawDesc = String(item[f.field_description] || '');
const frags = rawDesc
  .split(/\r?\n|;|,(?!\d)/)
  .map(x => x.replace(/^\s*(\d{1,2}[.)]\s+|[-–—•*]\s*)/, '').trim())
  .filter(Boolean);

const parts = [];
for (const fr of frags) {
  const qo = fr.match(qtyOnly);
  if (qo && parts.length) { parts[parts.length - 1].qty = parseInt(qo[1], 10); continue; }
  const qm = fr.match(qtyIn);
  const qty = qm ? parseInt(qm[1], 10) : 1;
  const text = (qm ? fr.replace(qm[0], '') : fr).replace(/\s+/g, ' ').trim();
  if (!text) continue;
  parts.push({ text, qty, pns: findPns(text), ...classify(text) });
}
// Номера из поля «Номер детали (если известен)», которых ещё нет в описании
const known = new Set(parts.flatMap(x => x.pns));
for (const fr of String(item[f.field_part_number] || '').split(/[,;\n]+/)) {
  for (const n of findPns(fr)) {
    if (known.has(n)) continue;
    known.add(n);
    if (parts.length === 1 && !parts[0].pns.length) parts[0].pns.push(n); // одна деталь: номер относится к ней
    else parts.push({ text: 'номер ' + fr.trim(), qty: 1, pns: [n], rx: '', hrx: '', want_kit: false, hours: '' });
  }
}
if (!parts.length) parts.push({ text: '', qty: 1, pns: [], ...classify('') });

// Номера, считанные с фото деталей: при одной детали — к ней, иначе только в пояснение
if (plate && Array.isArray(plate.part_numbers) && plate.part_numbers.length) {
  if (parts.length === 1) plate.part_numbers.forEach(x => findPns(x).forEach(n => { if (!parts[0].pns.includes(n)) parts[0].pns.push(n); }));
  notes.push('С фото считаны номера деталей: ' + plate.part_numbers.join(', ') + '.');
}

const list = parts.slice(0, 10).map((x, k) => ({ i: k + 1, ...x }));
const p0 = list[0];

return [{ json: {
  model_norm: modelNorm, serial_prefix: serialPrefix, serial_num: serialNum,
  item_override: override, plate_note: notes.join('\n'),
  serial_full: serialFull, model_key: modelKey,
  // первая деталь — для совместимости и журнала
  name_regex: p0.rx, hist_regex: p0.hrx, pn_list: p0.pns, want_kit: p0.want_kit, hours: p0.hours,
  parts: list,
  parts_json: JSON.stringify(list.map(x => ({ i: x.i, rx: x.rx, hrx: x.hrx, pns: x.pns })))
} }];
