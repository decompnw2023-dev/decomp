// Номера от нейросети не проверены: в поля не пишем, только в комментарий с пометкой
return $input.all().map(it => {
  const d = it.json;
  const nums = [d.catalog_number, d.cross_numbers].filter(Boolean).join(', ');
  let comment = d.comment || '';
  if (nums) {
    comment = 'ВНИМАНИЕ: номера предложены ИИ без проверки по каталогу. Перед заказом сверьте с мануалом или у поставщика.\n'
            + 'Предположительные номера: ' + nums + '\n' + comment;
  }
  return { json: { ...d, catalog_number: null, cross_numbers: null,
                   confidence: 'Нужны уточнения', status: 'Нужны уточнения', comment, source: 'claude' } };
});
