// Сборка общего ответа по всем деталям заявки
const res = $('Результат из каталога').first().json;
const parsed = $('Разбор заявки для каталога').first().json;
const plateNote = parsed.plate_note || '';

const ai = new Map();
if ($('Защита от непроверенных номеров').isExecuted) {
  for (const it of $('Защита от непроверенных номеров').all()) ai.set(Number(it.json.part_idx), it.json);
}
const parts = (res.parts || []).map(r => {
  if (r.found) return r;
  const a = ai.get(Number(r.i)) || { catalog_number: null, cross_numbers: null, confidence: 'Нужны уточнения',
                                     status: 'Нужны уточнения', comment: r.history_note || 'Не найдено.' };
  const comment = ai.has(Number(r.i)) ? [a.comment, r.history_note].filter(Boolean).join('\n') : a.comment;
  return { ...r, ...a, comment, source: 'claude' };
});

const rank = { 'Высокая': 3, 'Средняя': 2, 'Нужны уточнения': 1 };
const worst = parts.reduce((w, x) => (rank[x.confidence] || 1) < (rank[w] || 3) ? x.confidence : w, 'Высокая');
const allReady = parts.every(x => x.catalog_number);

let catalog_number, cross_numbers, comment, source;
if (parts.length === 1) {
  const x = parts[0];
  catalog_number = x.catalog_number || null;
  cross_numbers = x.cross_numbers || null;
  comment = x.comment || '';
  source = x.source || 'catalog';
} else {
  const label = x => (x.label || 'деталь') + (x.qty > 1 ? ` — ${x.qty} шт` : '');
  const found = parts.filter(x => x.catalog_number);
  const same = x => String(x.label || '').replace(/\D/g, '') === String(x.catalog_number).replace(/\D/g, '');
  catalog_number = found.length ? found.map(x => same(x) ? `${x.catalog_number}${x.qty > 1 ? ` — ${x.qty} шт` : ''}` : `${x.catalog_number} (${label(x)})`).join('; ') : null;
  cross_numbers = null;
  const check = parts.filter(x => !x.catalog_number || x.status === 'Нужны уточнения').length;
  const head = `Деталей в заявке: ${parts.length}. Номер подобран: ${found.length}, нужно уточнить: ${check}.`;
  const blocks = parts.map((x, k) => `===== ${k + 1}. ${x.catalog_number && same(x) ? x.catalog_number + (x.qty > 1 ? ` — ${x.qty} шт` : '') : label(x) + ' — ' + (x.catalog_number || 'номер не подобран')} (${x.confidence}) =====\n${x.comment || ''}`);
  comment = [head, ...blocks].join('\n\n');
  source = 'multi';
}
if (res.memory_note) comment = res.memory_note + '\n' + comment;
if (plateNote) comment = plateNote + '\n' + comment;

return [{ json: {
  item_id: res.item_id,
  catalog_number, cross_numbers,
  confidence: parts.length === 1 ? (parts[0].confidence || worst) : worst,
  status: allReady && worst !== 'Нужны уточнения' && parts.every(x => x.status !== 'Нужны уточнения') ? 'Готово' : 'Нужны уточнения',
  comment, source,
  parts_count: parts.length
} }];
