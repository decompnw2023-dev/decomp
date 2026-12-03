// Разбор результатов поиска по каждой детали заявки
const allCatAll = $('Поиск в каталоге').all().map(i => i.json || {}).filter(r => r.part_number);
const histAll = $('Поиск в истории').all().map(i => i.json || {}).filter(r => r.src);
const itemId = $('Получить данные заявки').first().json.result.item.id;
const p = $('Разбор заявки для каталога').first().json;
const parts = (p.parts && p.parts.length) ? p.parts
  : [{ i: 1, text: '', rx: p.name_regex || '', hrx: p.hist_regex || '', want_kit: !!p.want_kit, hours: p.hours || '', pns: p.pn_list || [], qty: 1 }];

// Год выпуска: с шильды, иначе из поля заявки
const fset = $('Настройки — коды полей Bitrix').first().json;
const srcItem = $('Получить данные заявки').first().json.result.item;
const plateYear = $('Разбор шильды').isExecuted ? ($('Разбор шильды').first().json.plate || {}).year : null;
let yv = plateYear || srcItem[fset.field_year];
if (Array.isArray(yv)) yv = yv[0];
let yr = parseInt(String(yv || '').replace(/\D/g, ''), 10) || 0;
if (yr < 1980 || yr > 2035) yr = 0;

// Память по серийному номеру: если года нет ни на фото, ни в заявке — берём с шильды прошлой заявки по этой же машине
let memNote = '', memYear = null;
if (!yr && $('Память по серийному').isExecuted) {
  const mem = $('Память по серийному').all().map(i => i.json || {})
    .filter(r => /^\d{4}$/.test(String(r.year || '')) && +r.year >= 1980 && +r.year <= 2035);
  const years = [...new Set(mem.map(r => +r.year))];
  if (years.length === 1) {
    yr = memYear = years[0];
    const m = mem[0];
    memNote = `Год выпуска ${yr} взят из заявки №${m.item_id} от ${m.run_date} (фото шильды этой же машины, сер. № ${p.serial_full}) — сверьте.`;
  } else if (years.length > 1) {
    memNote = `По сер. № ${p.serial_full} в прошлых заявках с шильды прочитаны разные годы (${years.join(', ')}) — год не подставлен, укажите его в заявке.`;
  }
}

const short = (s, n = 80) => { s = String(s || '').replace(/\s+/g, ' ').trim(); return s.length > n ? s.slice(0, n - 1) + '…' : s; };
const fmtDate = d => d ? String(d).slice(0, 10) : 'дата не указана';
const isWuxRow = r => /wuxi|wux/i.test(r.filename || '') || /^WUX/i.test(String(r.serial_from || r.serial_to || ''));
const isSup = r => /superseded/i.test(r.remarks || '');
// Строки без part_idx (старый формат запроса) считаем относящимися к первой детали
const idxOf = r => (r.part_idx == null ? 1 : Number(r.part_idx));

function solve(part) {
  const rx = part.rx || '';
  const hours = part.hours || '';
  const wantKitReq = !!part.want_kit || rx === 'kit';
  // Слова вроде «Trafokit» — не наборы: при поиске наборов такие строки отбрасываем
  const fakeKit = r => wantKitReq && /[a-z]kits?\b/i.test(r.part_name || '') && !/\bkits?\b/i.test(r.part_name || '');
  const allCat = allCatAll.filter(r => idxOf(r) === part.i && !fakeKit(r));
  // Строки документов, в серийный диапазон которых машина НЕ попадает, отбрасываем
  const outRows = allCat.filter(r => r.match_quality === 'out');
  let catRows = allCat.filter(r => r.match_quality !== 'out');
  const hist = histAll.filter(r => idxOf(r) === part.i);

  // ---------- История подборов ----------
  const hRows = hist.filter(r => r.src === 'history');
  const hSerial = hRows.filter(r => r.match_kind === 'serial');
  const hSerialTypeAll = hSerial.filter(r => r.type_match);
  const hModelTypeAll = hRows.filter(r => r.match_kind === 'model' && r.type_match);
  const hSerialType = hSerialTypeAll.filter(r => r.part_number);
  const hModelType = hModelTypeAll.filter(r => r.part_number);
  const hPnHist = hRows.filter(r => r.match_kind === 'pn');
  const cPnAll = hist.filter(r => r.src === 'catalog_pn');
  const cPn = cPnAll.filter(r => !r.ocr_weak);               // подтверждённые
  const cPnWeak = cPnAll.filter(r => r.ocr_weak);            // только из сканов старых каталогов

  function groupHist(list) {
    const m = new Map();
    for (const r of list) {
      const key = r.part_number_norm || r.part_number || short(r.part_name, 30);
      if (!m.has(key)) m.set(key, { pn: r.part_number, names: new Set(), quotes: [] });
      const g = m.get(key);
      if (r.part_name) g.names.add(short(r.part_name, 60));
      g.quotes.push(r);
    }
    return [...m.values()];
  }
  const fmtHist = g => {
    const q = g.quotes.sort((a, b) => String(b.quote_date || '').localeCompare(String(a.quote_date || '')))[0];
    const price = q.price != null ? `${q.price} ${q.currency || ''}`.trim() : 'цена не указана';
    return `${g.pn || 'без номера'} — ${[...g.names].slice(0, 2).join(' / ') || 'без названия'}; ${fmtDate(q.quote_date)}, ${price}${q.supplier ? ', ' + q.supplier : ''}; задача: ${short(q.task_subject, 70)}`;
  };

  const histLines = [];
  if (hSerial.length) {
    const list = hSerialTypeAll.length ? hSerialTypeAll : hSerial;
    histLines.push(`История DECOMP: эту машину (сер. № ${p.serial_full}) мы уже обслуживали` +
      (hSerialTypeAll.length ? ', такие детали брали:' : '; такую деталь не брали, другие позиции:'));
    groupHist(list).slice(0, 5).forEach(g => histLines.push(fmtHist(g)));
  } else if (hModelTypeAll.length) {
    histLines.push('История DECOMP: для такой же модели брали:');
    groupHist(hModelTypeAll).slice(0, 5).forEach(g => histLines.push(fmtHist(g)));
  }
  if (hPnHist.length) {
    histLines.push('История DECOMP по указанному номеру детали:');
    groupHist(hPnHist).slice(0, 3).forEach(g => histLines.push(fmtHist(g)));
  }
  if (cPn.length) {
    const models = [...new Set(cPn.map(r => r.model_hint).filter(Boolean))].slice(0, 12);
    const pns = [...new Set(cPn.map(r => r.part_number))];
    histLines.push(`По мануалам Atlas Copco номер ${pns.join(', ')} (${short(cPn[0].part_name, 50)}) применяется в моделях: ${models.join(', ')}.`);
  }
  if (histLines.some(l => /\d+(\.\d+)? (RMB|RUB|EUR|USD)/.test(l))) histLines.push('Цены из истории — ориентир на дату подбора, не текущие.');
  const histNote = histLines.join('\n');

  // Пометка, если в каталоге есть только документы для других серийных диапазонов
  let outNote = '';
  if (!catRows.length && outRows.length) {
    const files = [...new Set(outRows.map(r => r.filename))].slice(0, 3).join('; ');
    outNote = `В каталоге Atlas Copco есть документы на эту модель, но для других серийных номеров (${files}). Для сер. № ${p.serial_full} данных в каталоге нет.`;
  }

  // Документы более позднего поколения («2016 generation», «2018 generation») не подходят старой машине
  let genNote = '';
  if (yr && catRows.length) {
    const genYear = r => { const m = String(r.filename || '').match(/(\d{4})\s*generation/i); return m ? +m[1] : null; };
    const keep = catRows.filter(r => { const g = genYear(r); return !g || yr >= g - 1; });
    if (keep.length && keep.length < catRows.length) {
      catRows = keep;
      genNote = `Учтён год выпуска ${yr}: документы более поздних поколений исключены.`;
    }
  }

  // Номера, прочитанные только со сканов старых каталогов (и не подтверждённые другим источником),
  // в поле «Каталожный номер» не попадают — только в комментарий
  const weakAll = catRows.filter(r => r.ocr_weak);
  if (weakAll.length) catRows = catRows.filter(r => !r.ocr_weak);
  let scanNote = '';
  if (weakAll.length) {
    const g = new Map();
    for (const r of weakAll) {
      if (!g.has(r.part_number)) g.set(r.part_number, { r, names: new Set() });
      g.get(r.part_number).names.add(short(r.part_name, 40));
    }
    const lines = [...g.values()].slice(0, 5).map(({ r, names }) => {
      const doc = String(r.filename || '').match(/\((\d{4})(?:-\d{2})?\)/);
      return `${r.part_number} — ${[...names].join(' / ') || 'без названия'}; скан каталога${doc ? ' ' + doc[1] + ' г.' : ''} (${short(r.filename, 50)})` +
        (r.pn_assumed ? ', номер дополнен «00»/нулём по предположению' : '') +
        (/неуверенно|неясно/.test(r.ocr_flags || '') ? ', прочитан неуверенно' : '');
    });
    scanNote = 'Найдено только в сканах старых каталогов (не подтверждено другим источником, в поле номера не ставится — сверьте по мануалу):\n' + lines.join('\n');
  }
  if (cPnWeak.length && !cPn.length) {
    const pns = [...new Set(cPnWeak.map(r => r.part_number))].slice(0, 5).join(', ');
    scanNote += (scanNote ? '\n' : '') + `Указанный номер ${pns} найден только в сканах старых каталогов (не подтверждён другим источником) — сверьте по мануалу.`;
  }

  // ---------- 1. Каталог мануалов ----------
  if (catRows.length) {
    const serialRows = catRows.filter(r => r.match_quality === 'serial');
    let pool = serialRows.length ? serialRows : catRows;

    // Машины Wuxi (серийный WUX…): берём китайские документы, если они есть
    let wuxNote = '';
    if (p.serial_prefix === 'WUX' && !serialRows.length) {
      const wuxRows = pool.filter(isWuxRow);
      if (wuxRows.length) pool = wuxRows;
      else wuxNote = 'ВНИМАНИЕ: машина китайской сборки (Wuxi, сер. № ' + p.serial_full + '), а в каталоге для этой модели только документы бельгийской сборки (API). Номера Wuxi могут отличаться — сверьте перед заказом.';
    }

    // Сужение по году выпуска, если серийный номер не помог
    let yearNote = '';
    if (!serialRows.length && yr) {
      const is2018 = r => /2018 generation/i.test(r.filename || '');
      const edYear = r => { const m = String(r.filename || '').match(/\((\d{4})-\d{2}\)/); return m ? +m[1] : null; };
      let filtered = pool;
      if (yr >= 2018) {
        if (pool.some(is2018)) filtered = pool.filter(is2018);
      } else {
        const older = pool.filter(r => !is2018(r));
        if (older.length) filtered = older;
        const byEd = filtered.filter(r => { const e = edYear(r); return e === null || e <= yr + 1; });
        if (byEd.length) filtered = byEd;
      }
      if (filtered.length < pool.length) {
        pool = filtered;
        yearNote = `Учтён год выпуска ${yr}: показаны каталоги, подходящие по году.`;
      }
    }

    const strict = new RegExp('^\\s*((oil|air)[\\s/,-]*)?(' + rx + ')', 'i');
    const extras = /housing|sensor|switch|bracket|holder|hose|pipe|cover|bolt|screw|nut|washer/i;
    let core, kitNote = '';
    if (rx === 'kit') {
      // Набор / комплект ТО: только киты; при указанном интервале — киты этого интервала
      const kits = pool.filter(r => r.is_kit);
      core = kits.length ? kits : pool;
      if (hours) {
        const txt = r => (r.part_name || '') + ' ' + (r.remarks || '');
        const hRe = new RegExp('(^|\\D)' + hours + '(\\D|$)');
        const named = core.filter(r => hRe.test(r.part_name || ''));
        const svc = core.filter(r => hRe.test(txt(r)) && /service|maintenance|\bpm\b|level|overhaul|сервис/i.test(r.part_name || ''));
        const any = core.filter(r => hRe.test(txt(r)));
        const pick = named.length ? named : svc.length ? svc : any;
        if (pick.length) {
          core = pick;
          kitNote = (named.length || svc.length)
            ? `Учтён интервал ТО ${hours} ч.`
            : `Готового комплекта «ТО ${hours}» для этой машины в каталоге нет. Ниже комплекты с интервалом замены ${hours} ч — из них складывается ТО ${hours}; состав согласуйте.`;
        }
      }
    } else {
      core = pool.filter(r =>
        strict.test(r.part_name) &&
        !extras.test(r.part_name.replace(strict, '')) &&
        (wantKitReq || !r.is_kit));
      if (!core.length) {
        core = pool;
        if (!wantKitReq && pool.length && pool.every(r => r.is_kit))
          kitNote = 'Отдельной детали в подходящих каталогах нет — она есть только в составе комплекта. Проверьте, нужен ли комплект.';
      }
      if (wantKitReq) {
        const kits = core.filter(r => r.is_kit);
        if (kits.length) core = kits;
      }
    }

    // Влагоотделители не считаем основной деталью, если в заявке не просят именно их
    const descText = String(part.text || '');
    if (!/влаг|вод|конденс|water|liquid/i.test(descText)) {
      const dry = core.filter(r => !r.wet);
      if (dry.length) core = dry;
    }

    // Номера из старых редакций, заменённые в новой, — не основные
    let supRows = [];
    const curCore = core.filter(r => !isSup(r));
    if (curCore.length && curCore.length < core.length) {
      supRows = core.filter(isSup);
      core = curCore;
    }

    function group(list) {
      const m = new Map();
      for (const r of list) {
        if (!m.has(r.part_number)) m.set(r.part_number, { ...r, names: new Set(), files: new Set() });
        const g = m.get(r.part_number);
        g.names.add(r.part_name.trim());
        g.files.add(r.filename);
      }
      return [...m.values()].sort((a, b) => a.part_number.localeCompare(b.part_number));
    }
    const main = group(core);
    const coreNums = new Set(main.map(g => g.part_number));
    const sup = group(supRows.filter(r => !coreNums.has(r.part_number)));
    const supNums = new Set(sup.map(g => g.part_number));
    const askWet = /влаг|вод|конденс|water|liquid/i.test(descText);
    const other = group(pool.filter(r => !coreNums.has(r.part_number) && !supNums.has(r.part_number) && !isSup(r) && (askWet || !r.wet)));

    let confidence, status;
    if (serialRows.length && main.length === 1) { confidence = 'Высокая'; status = 'Готово'; }
    else if (main.length === 1 || ((serialRows.length || yearNote) && main.length <= 3)) { confidence = 'Средняя'; status = 'Готово'; }
    else { confidence = 'Нужны уточнения'; status = 'Нужны уточнения'; }
    if ((wuxNote || /только в составе комплекта/.test(kitNote)) && confidence === 'Высокая') confidence = 'Средняя';
    // Просили отдельную деталь, а нашёлся только комплект — номер показываем, но заявку не закрываем
    if (/только в составе комплекта/.test(kitNote)) status = 'Нужны уточнения';

    const fmt = g => `${g.part_number} — ${[...g.names].join(' / ')}${g.is_kit ? ' (комплект)' : ''}; мануал: ${[...g.files][0]}` +
      (g.serial_from ? `, действует с сер. № ${g.serial_from}` : '') +
      (g.serial_to ? ` по сер. № ${g.serial_to}` : '');

    let comment = (serialRows.length
      ? 'Найдено в каталоге Atlas Copco с учётом серийного номера.'
      : 'Найдено в каталоге Atlas Copco только по модели (серийный номер не учтён или не попал в диапазоны мануалов), проверьте применимость.')
      + (wuxNote ? '\n' + wuxNote : '')
      + (genNote ? '\n' + genNote : '')
      + (yearNote ? '\n' + yearNote : '')
      + (kitNote ? '\n' + kitNote : '')
      + '\nОсновные варианты:\n' + main.slice(0, 5).map(fmt).join('\n');
    if (main.length > 1) comment += '\nВариантов несколько: выбор зависит от исполнения, сверьте по мануалу.';
    if (sup.length) comment += '\nНомера из старых редакций документов (заменены в новых): ' + sup.slice(0, 5).map(g => g.part_number).join(', ');
    if (other.length) comment += '\nСопутствующие позиции:\n' + other.slice(0, 5).map(fmt).join('\n');
    if (scanNote) comment += '\n' + scanNote;
    if (histNote) comment += '\n' + histNote;

    return {
      found: true, source: 'catalog',
      catalog_number: confidence === 'Нужны уточнения' ? null : main[0].part_number,
      cross_numbers: (confidence !== 'Нужны уточнения' && main.length > 1) ? main.slice(1, 6).map(g => g.part_number).join(', ') : null,
      confidence, comment, status
    };
  }

  // ---------- 2. История подборов ----------
  let main = null, head = '', source = '';
  if (hSerialType.length) {
    main = groupHist(hSerialType); source = 'history';
    head = 'В каталоге мануалов не найдено. Найдено в истории подборов DECOMP по серийному номеру этой машины.';
  } else if (hModelType.length) {
    main = groupHist(hModelType); source = 'history';
    head = 'В каталоге мануалов не найдено. Найдено в истории подборов DECOMP для такой же модели (не по серийному номеру), проверьте применимость.';
  } else if (cPn.length || hPnHist.length) {
    main = cPn.length ? [{ pn: cPn[0].part_number, names: new Set([short(cPn[0].part_name, 60)]), quotes: [] }] : groupHist(hPnHist);
    source = 'part_number';
    head = 'Указанный номер детали найден в базе DECOMP.';
  }

  if (main && main.length) {
    let confidence, status;
    if (main.length === 1 || (hSerialType.length && main.length <= 3)) { confidence = 'Средняя'; status = 'Готово'; }
    else { confidence = 'Нужны уточнения'; status = 'Нужны уточнения'; }
    const comment = (outNote ? outNote + '\n' : '') + head + (scanNote ? '\n' + scanNote : '') + (histNote ? '\n' + histNote : '');
    return {
      found: true, source,
      catalog_number: confidence === 'Нужны уточнения' ? null : main[0].pn,
      cross_numbers: (confidence !== 'Нужны уточнения' && main.length > 1) ? main.slice(1, 6).map(g => g.pn).filter(Boolean).join(', ') || null : null,
      confidence, comment, status
    };
  }

  // ---------- 3. Ничего не найдено → Claude ----------
  return { found: false, history_note: [outNote, scanNote, histNote].filter(Boolean).join('\n') };
}

const results = parts.map(part => ({ i: part.i, label: part.text || '', qty: part.qty || 1, ...solve(part) }));
return [{ json: {
  found: results.every(r => r.found),
  item_id: itemId,
  parts: results,
  unfound: results.filter(r => !r.found).map(r => r.i),
  mem_year: memYear, memory_note: memNote
} }];
