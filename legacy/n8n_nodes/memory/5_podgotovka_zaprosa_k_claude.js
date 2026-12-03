// Отдельный запрос к нейросети по каждой детали, которую не нашли в базе
const f = $('Настройки — коды полей Bitrix').first().json;
const src = $('Получить данные заявки').first().json.result.item;
const parsed = $('Разбор заявки для каталога').first().json;
const item = { ...src, ...(parsed.item_override || {}) };
const plate = $('Разбор шильды').isExecuted ? ($('Разбор шильды').first().json.plate || null) : null;
const res = $('Результат из каталога').first().json;

const v = x => {
  if (Array.isArray(x)) x = x.filter(y => y !== null && y !== '').join(', ');
  return (x === null || x === undefined || x === false || String(x).trim() === '') ? null : String(x).trim();
};
const pick = (code, plateVal) => v(plateVal) || v(item[code]);

const machine = [
  'Данные компрессора:',
  `Бренд: ${v(item[f.field_brand]) || 'не указан'}`,
  `Модель: ${v(item[f.field_model]) || 'не указана'}`,
  `Серийный номер: ${v(item[f.field_serial]) || 'не указан'}`,
  `Год выпуска: ${pick(f.field_year, plate && plate.year) || (res.mem_year ? res.mem_year + ' (с фото шильды из прошлой заявки по этой же машине)' : 'не указан')}`,
  `Давление, бар: ${pick(f.field_pressure, plate && plate.pressure_bar) || 'не указано'}`,
  `Мощность, кВт: ${pick(f.field_power, plate && plate.power_kw) || 'не указана'}`,
  `Производительность: ${pick(f.field_capacity, plate && plate.capacity) || 'не указана'}`,
];
if (plate && plate.readable) {
  machine.push('Часть данных взята с фото шильды (они надёжнее текста заявки).');
  if (plate.notes) machine.push('Прочее с фото: ' + plate.notes);
} else if (plate) machine.push('Фото приложено, но не читается.');
else machine.push('Фото шильды не приложено.');

const parts = (parsed.parts && parsed.parts.length) ? parsed.parts : [{ i: 1, text: v(item[f.field_description]) || '', pns: parsed.pn_list || [] }];
const unfound = (res.parts || []).filter(r => !r.found);

return unfound.map(r => {
  const part = parts.find(x => x.i === r.i) || { text: '', pns: [] };
  const lines = [...machine, '',
    `Запрошенная деталь: ${part.text || v(item[f.field_description]) || 'не указана'}`,
    part.pns && part.pns.length ? `Номер детали из заявки: ${part.pns.join(', ')}` : 'Номер детали в заявке не указан.',
    ''];
  lines.push(parsed.model_norm
    ? `Внутренний каталог: модель распознана как «${parsed.model_norm}», но подходящая деталь в каталоге не найдена.`
    : 'Внутренний каталог: модель вне каталога или не распознана.');
  if (r.history_note) lines.push('', 'История подборов DECOMP и данные каталога по этой детали (проверенные данные компании):', r.history_note);
  lines.push('', 'Определи деталь по инструкции из системного промпта и верни ответ строго в формате JSON.');
  return { json: { item_id: src.id, part_idx: r.i, user_message: lines.join('\n') } };
});
