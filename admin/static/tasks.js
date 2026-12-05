/* изменено 2026-09-30 20:10 */
/* ============================================================
   Ежедневник (/tasks) — те же задачи, что в чате с @Spihki_bot (общая spihki.db).
   API: GET /api/tasks → доска; POST /api/tasks {text,date,time,repeat};
        POST /api/tasks/{id} {action: done|cancel|reopen|move|edit, ...}. Каждый ответ — свежая доска.
   Галочка — сразу на сервер, «Вернуть» 6 с (reopen; следующую повторяющуюся убираем по spawned_id).
   ============================================================ */
(function(){
  var $ = Pult.$, esc = Pult.esc, tg = Pult.tg;
  var BOARD = null;
  var WD = ['вс','пн','вт','ср','чт','пт','сб'];
  var MON = ['янв','фев','мар','апр','мая','июн','июл','авг','сен','окт','ноя','дек'];
  var REPEAT_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M17 2l3 3-3 3"/><path d="M4 11V9a4 4 0 014-4h12"/><path d="M7 22l-3-3 3-3"/><path d="M20 13v2a4 4 0 01-4 4H4"/></svg>';
  var CHECK = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 12.5l4.5 4.5L19 7.5"/></svg>';
  var CAL = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" aria-hidden="true"><rect x="3.5" y="5" width="17" height="15" rx="2.5"/><path d="M3.5 10h17M8 3v4M16 3v4"/></svg>';

  function isoToDate(s){ var m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(s || ''); return m ? new Date(+m[1], +m[2]-1, +m[3]) : null; }
  function shortDay(iso){ var d = isoToDate(iso); return d ? WD[d.getDay()] + ', ' + d.getDate() + ' ' + MON[d.getMonth()] : ''; }
  function plural(n, a, b, c){ var m10 = n % 10, m100 = n % 100;
    return (m10 === 1 && m100 !== 11) ? a : (m10 >= 2 && m10 <= 4 && (m100 < 10 || m100 >= 20)) ? b : c; }

  // ---------- выбор дня: Сегодня / Завтра / Дата… / Без даты ----------
  function dayPicker(root, onChange){
    var val = null;
    root.innerHTML =
      '<button type="button" class="chip" data-k="today" role="radio">Сегодня</button>' +
      '<button type="button" class="chip" data-k="tomorrow" role="radio">Завтра</button>' +
      '<span class="chip chip-input" data-k="pick" role="radio">' + CAL + '<span class="pick-lbl">Дата…</span>' +
        '<input type="date" aria-label="Выбрать дату"></span>' +
      '<button type="button" class="chip" data-k="none" role="radio">Без даты</button>';
    var inp = root.querySelector('input[type=date]');
    function paint(){
      var k = !val ? 'none' : val === BOARD.today ? 'today' : val === BOARD.tomorrow ? 'tomorrow' : 'pick';
      root.querySelectorAll('[data-k]').forEach(function(c){
        var on = c.dataset.k === k; c.classList.toggle('is-on', on); c.setAttribute('aria-checked', String(on));
      });
      root.querySelector('.pick-lbl').textContent = k === 'pick' ? shortDay(val) : 'Дата…';
    }
    root.addEventListener('click', function(e){
      var c = e.target.closest('button[data-k]'); if (!c) return;
      val = c.dataset.k === 'today' ? BOARD.today : c.dataset.k === 'tomorrow' ? BOARD.tomorrow : null;
      Pult.haptic('light'); paint(); onChange && onChange(val);
    });
    inp.addEventListener('change', function(){ if (inp.value) { val = inp.value; paint(); onChange && onChange(val); } });
    return {
      get: function(){ return val; },
      set: function(v){ val = v || null; inp.value = v || ''; paint(); }
    };
  }

  function timeField(inp, clearBtn){
    function paint(){ inp.classList.toggle('has-val', !!inp.value); clearBtn.hidden = !inp.value; }
    inp.addEventListener('input', paint); inp.addEventListener('change', paint);
    clearBtn.addEventListener('click', function(){ inp.value = ''; paint(); Pult.haptic('light'); });
    return { get: function(){ return inp.value || ''; }, set: function(v){ inp.value = v || ''; paint(); } };
  }

  // ---------- рендер ----------
  var GROUPS = [
    ['overdue', 'Просрочено', 'overdue'],
    ['today', 'Сегодня', ''],
    ['tomorrow', 'Завтра', ''],
    ['later', 'Позже', ''],
    ['nodate', 'Без даты', '']
  ];

  function taskRow(t, group){
    var meta = [];
    if (group === 'overdue') meta.push('<span class="t-m t-late">' + esc(t.day_label || '') + (t.due_time ? ' · ' + esc(t.due_time) : '') + '</span>');
    else {
      if (group === 'later' && t.day_label) meta.push('<span class="t-m">' + esc(t.day_label) + '</span>');
      if (t.due_time) meta.push('<span class="t-time">' + esc(t.due_time) + '</span>');
    }
    if (t.repeat_label) meta.push('<span class="t-m">' + REPEAT_ICON + esc(t.repeat_label) + '</span>');
    if (t.direction) meta.push('<span class="tag">' + esc(t.direction) + '</span>');
    return '<div class="task" data-id="' + t.id + '">' +
      '<button type="button" class="check" data-act="done" aria-label="Выполнено: ' + esc(t.text) + '"><span class="box">' + CHECK + '</span></button>' +
      '<button type="button" class="task-main" data-act="open" aria-label="Изменить: ' + esc(t.text) + '">' +
        '<span class="t-text">' + esc(t.text) + '</span><span class="t-meta">' + meta.join('') + '</span></button></div>';
  }

  function render(){
    var b = BOARD, g = b.groups, html = '';
    $('dayTitle').textContent = b.today_label;
    var nToday = g.today.length, nOver = g.overdue.length, nDone = b.done_today.length;
    var sub = [];
    sub.push(nToday ? '<b>' + nToday + '</b> ' + plural(nToday, 'задача', 'задачи', 'задач') + ' на сегодня' : 'на сегодня пусто');
    if (nOver) sub.push('<span class="warn">' + nOver + ' ' + plural(nOver, 'просрочена', 'просрочены', 'просрочено') + '</span>');
    if (nDone) sub.push('сделано ' + nDone);
    $('daySub').innerHTML = sub.join(' · ');

    GROUPS.forEach(function(gr){
      var key = gr[0], list = g[key];
      if (key === 'today' && !list.length) {
        html += '<h2 class="section-title">Сегодня</h2>' +
          '<div class="empty-day"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="9"/><path d="M8 12.5l3 3 5-6"/></svg>' +
          '<p class="big">' + (nDone ? 'На сегодня всё сделано' : 'На сегодня задач нет') + '</p>' +
          '<p>Добавь выше — или просто напиши боту.</p></div>';
        return;
      }
      if (!list.length) return;
      html += '<h2 class="section-title ' + gr[2] + '">' + gr[1] + ' <span class="count">' + list.length + '</span></h2>' +
        '<div class="task-list ' + (key === 'overdue' ? 'overdue-list' : '') + '">' +
        list.map(function(t){ return taskRow(t, key); }).join('') + '</div>';
    });
    $('board').innerHTML = html;

    var dt = $('doneToggle'), dl = $('doneList');
    dt.classList.toggle('hidden', !nDone);
    $('doneCount').textContent = nDone || '';
    dl.innerHTML = b.done_today.map(function(t){
      return '<div class="task" data-id="' + t.id + '">' +
        '<button type="button" class="check" data-act="reopen" aria-label="Вернуть в работу: ' + esc(t.text) + '"><span class="box">' + CHECK + '</span></button>' +
        '<div class="task-main"><span class="t-text">' + esc(t.text) + '</span></div></div>';
    }).join('');
    if (!nDone) { dl.classList.add('hidden'); dt.setAttribute('aria-expanded', 'false'); }
  }

  function findTask(id){
    var g = BOARD.groups, all = [].concat(g.overdue, g.today, g.tomorrow, g.later, g.nodate);
    for (var i = 0; i < all.length; i++) if (all[i].id === id) return all[i];
    return null;
  }

  function load(){
    return Pult.api('/api/tasks').then(function(b){ BOARD = b; render(); })
      .catch(function(e){ $('daySub').textContent = 'Не удалось загрузить: ' + e.message; });
  }

  function act(id, body){
    return Pult.api('/api/tasks/' + id, body).then(function(b){ BOARD = b; render(); return b; });
  }

  // ---------- «Вернуть» ----------
  var snackTimer = null, snackUndo = null;
  function snack(text, undo){
    var el = $('snack');
    $('snackText').textContent = text; snackUndo = undo;
    $('snackUndo').hidden = !undo;
    el.classList.add('show');
    clearTimeout(snackTimer);
    snackTimer = setTimeout(function(){ el.classList.remove('show'); snackUndo = null; }, 6000);
  }
  $('snackUndo').addEventListener('click', function(){
    var fn = snackUndo; snackUndo = null; $('snack').classList.remove('show');
    if (fn) fn();
  });

  function markDone(id){
    var t = findTask(id); if (!t) return;
    var row = document.querySelector('#board .task[data-id="' + id + '"]');
    if (row) row.classList.add('is-done');
    Pult.haptic('success');
    act(id, { action: 'done' }).then(function(b){
      var extra = t.repeat_label ? ' · следующая создана' : '';
      snack('Готово: ' + t.text + extra, function(){
        act(id, { action: 'reopen', spawned_id: b.next_id || null })
          .then(function(){ Pult.haptic('light'); })
          .catch(function(e){ Pult.toast(e.message, true); });
      });
    }).catch(function(e){ if (row) row.classList.remove('is-done'); Pult.toast(e.message, true); load(); });
  }

  // ---------- делегирование кликов по доске ----------
  function onBoardClick(e){
    var btn = e.target.closest('[data-act]'); if (!btn) return;
    var id = +btn.closest('.task').dataset.id;
    if (btn.dataset.act === 'done') markDone(id);
    else if (btn.dataset.act === 'open') openSheet(id);
    else if (btn.dataset.act === 'reopen') {
      Pult.haptic('light');
      act(id, { action: 'reopen' }).then(function(){ snack('Вернул в работу'); }).catch(function(e){ Pult.toast(e.message, true); });
    }
  }
  $('board').addEventListener('click', onBoardClick);
  $('doneList').addEventListener('click', onBoardClick);
  $('doneToggle').addEventListener('click', function(){
    var open = $('doneList').classList.toggle('hidden') === false;
    this.setAttribute('aria-expanded', String(open));
  });

  // ---------- добавление ----------
  var addDay, addTime, addRepeat = '';
  function resetAdd(){
    $('addText').value = ''; $('addGo').disabled = true;
    addDay.set(BOARD.today); addTime.set(''); setRepeat('');
  }
  function setRepeat(v){
    addRepeat = v;
    $('addRepeat').querySelectorAll('button').forEach(function(b){
      var on = b.dataset.v === v; b.classList.toggle('is-on', on); b.setAttribute('aria-checked', String(on)); b.setAttribute('role', 'radio');
    });
    updateHint();
  }
  function updateHint(){
    var h = 'Со временем — сам напомню в чате.';
    if (addRepeat && !addDay.get()) h = 'Повтор без даты начнётся с ближайшего подходящего дня.';
    $('addHint').textContent = h;
  }
  $('addRepeat').addEventListener('click', function(e){
    var b = e.target.closest('button'); if (!b) return; setRepeat(b.dataset.v); Pult.haptic('light');
  });
  $('addText').addEventListener('input', function(){ $('addGo').disabled = !this.value.trim(); });
  $('addText').addEventListener('focus', function(){ $('addOpts').hidden = false; $('addCard').classList.add('focus'); });
  $('addCard').addEventListener('submit', function(e){
    e.preventDefault();
    var text = $('addText').value.trim(); if (!text) return;
    var go = $('addGo'); Pult.busy(go, true);
    Pult.api('/api/tasks', { text: text, date: addDay.get(), time: addTime.get() || null, repeat: addRepeat || null })
      .then(function(b){
        BOARD = b; render(); resetAdd(); Pult.haptic('success');
        snack(b.reminder_at ? 'Добавил — напомню ' + b.reminder_at.slice(8, 10) + '.' + b.reminder_at.slice(5, 7) + ' в ' + b.reminder_at.slice(11, 16) : 'Добавил',
          function(){ act(b.added_id, { action: 'cancel' }).catch(function(err){ Pult.toast(err.message, true); }); });
        $('addText').focus();
      })
      .catch(function(err){ Pult.toast(err.message, true); })
      .then(function(){ Pult.busy(go, false); go.disabled = !$('addText').value.trim(); });
  });
  document.addEventListener('click', function(e){
    // свернуть параметры, если ушли из карточки добавления и ничего не набрано
    if (!$('addCard').contains(e.target) && !$('addText').value.trim()) { $('addOpts').hidden = true; $('addCard').classList.remove('focus'); }
  });

  // ---------- шторка задачи ----------
  var sheetDay, sheetTime, sheetId = null;
  function openSheet(id){
    var t = findTask(id); if (!t) return;
    sheetId = id;
    $('sheetText').value = t.text;
    sheetDay.set(t.due_date); sheetTime.set(t.due_time);
    var rp = $('sheetRepeat');
    rp.hidden = !t.repeat_label;
    rp.innerHTML = t.repeat_label ? REPEAT_ICON + 'Повторяется ' + esc(t.repeat_label) + ' — остановить можно кнопкой «Удалить»' : '';
    $('scrim').classList.add('open'); $('sheet').classList.add('open');
    Pult.haptic('light');
  }
  function closeSheet(){ sheetId = null; $('scrim').classList.remove('open'); $('sheet').classList.remove('open'); }
  $('scrim').addEventListener('click', closeSheet);
  document.addEventListener('keydown', function(e){ if (e.key === 'Escape' && sheetId) closeSheet(); });

  $('sheetSave').addEventListener('click', function(){
    var t = findTask(sheetId); if (!t) return closeSheet();
    var id = sheetId, btn = this, chain = Promise.resolve();
    var text = $('sheetText').value.trim();
    if (!text) { Pult.toast('Текст задачи пустой', true); return; }
    if (text !== t.text) chain = chain.then(function(){ return act(id, { action: 'edit', text: text }); });
    var d = sheetDay.get(), tm = sheetTime.get();
    if ((d || null) !== (t.due_date || null) || (tm || '') !== (t.due_time || '')) {
      chain = chain.then(function(){ return act(id, { action: 'move', date: d, time: tm }); });
    }
    Pult.busy(btn, true);
    chain.then(function(b){ closeSheet(); if (b) { snack(b.reminder_at ? 'Сохранил — напомню ' + b.reminder_at.slice(11, 16) : 'Сохранил'); } })
      .catch(function(e){ Pult.toast(e.message, true); })
      .then(function(){ Pult.busy(btn, false); });
  });
  $('sheetDone').addEventListener('click', function(){ var id = sheetId; closeSheet(); markDone(id); });
  $('sheetDel').addEventListener('click', function(){
    var t = findTask(sheetId); if (!t) return closeSheet();
    var id = sheetId;
    Pult.confirmAsync('Удалить «' + t.text + '»?' + (t.repeat_label ? ' Повтор тоже остановится.' : '')).then(function(ok){
      if (!ok) return;
      closeSheet();
      act(id, { action: 'cancel' }).then(function(){
        Pult.haptic('warning');
        snack('Удалил: ' + t.text, function(){ act(id, { action: 'reopen' }).catch(function(e){ Pult.toast(e.message, true); }); });
      }).catch(function(e){ Pult.toast(e.message, true); });
    });
  });

  // ---------- старт ----------
  Pult.boot({ back: false, onReady: function(){
    // своя «Назад»: сначала закрывает шторку, потом — в хаб
    if (tg && tg.BackButton) {
      tg.BackButton.show();
      tg.BackButton.onClick(function(){ if (sheetId) closeSheet(); else location.href = '/'; });
    }
    load().then(function(){
      addDay = dayPicker($('addDay'), updateHint);
      addTime = timeField($('addTime'), $('addTimeClear'));
      sheetDay = dayPicker($('sheetDay'));
      sheetTime = timeField($('sheetTime'), $('sheetTimeClear'));
      if (BOARD) resetAdd();
    });
    document.addEventListener('visibilitychange', function(){ if (!document.hidden && !sheetId) load(); });
  }});
})();
