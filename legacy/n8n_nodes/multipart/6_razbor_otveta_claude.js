// Разбор ответов нейросети (по одному на каждую ненайденную деталь)
const prep = $('Подготовка запроса к Claude').all();
return $input.all().map((it, k) => {
  const r = it.json || {};
  const raw = (r.content || []).filter(b => b.type === 'text').map(b => b.text).join('\n');
  let d;
  try {
    const m = raw.replace(/```json|```/g, '').match(/\{[\s\S]*\}/);
    d = JSON.parse(m ? m[0] : raw);
  } catch (e) {
    d = { catalog_number: null, cross_numbers: null, confidence: 'Нужны уточнения', status: 'Нужны уточнения',
          comment: r.error ? 'Нейросеть не ответила, деталь нужно подобрать вручную.' : 'Не удалось разобрать ответ нейросети, деталь нужно подобрать вручную.' };
  }
  const part_idx = (prep[k] && prep[k].json.part_idx) || k + 1;
  return { json: { part_idx, catalog_number: d.catalog_number || null, cross_numbers: d.cross_numbers || null,
                   confidence: d.confidence || 'Нужны уточнения', status: d.status || 'Нужны уточнения', comment: d.comment || '' } };
});
