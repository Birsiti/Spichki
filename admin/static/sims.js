/* изменено 2026-11-16 21:31 */
/* Пульт «SIM» (16.11): номера Telegram, что делают, статус, даты подключения и пополнения.
   API — /api/sims (admin/app.py → admin/sims_db.py). */
(function(){
  var P = Pult, $ = P.$, esc = P.esc;

  function dmy(iso){ return iso ? iso.slice(8, 10) + '.' + iso.slice(5, 7) + '.' + iso.slice(0, 4) : ''; }
  function days(n){
    var a = Math.abs(n), m10 = a % 10, m100 = a % 100;
    var w = (m10 === 1 && m100 !== 11) ? 'день' : (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) ? 'дня' : 'дней';
    return a + ' ' + w;
  }
  function today(){ var d = new Date(Date.now() + 3 * 3600e3); return d.toISOString().slice(0, 10); }

  function dueHtml(s){
    if (!s.due) return '<div class="due none">Срок пополнения появится, когда внесёшь дату подключения или пополнения.</div>';
    var t = 'Пополнить до <b>' + dmy(s.due) + '</b>';
    if (s.due_left < 0) t += ' · срок прошёл ' + days(s.due_left) + ' назад';
    else if (s.due_left === 0) t += ' · сегодня';
    else t += ' · через ' + days(s.due_left);
    return '<div class="due ' + (s.due_state === 'ok' ? '' : s.due_state) + '">' + t + '</div>';
  }

  var opened = {};   // какие строки раскрыты — не схлопывать после сохранения даты
  var SHORT = { ok: 'работает', warn: 'работает частично', bad: 'не работает', idle: 'в запасе' };

  function card(s){
    var phone = s.phone || s.phone_set;
    var short = s.problem ? s.problem.text.split(':')[0].split(' — ')[0] : (s.status === 'idle' && s.tasks.length ? 'на паузе' : SHORT[s.status] || s.status_text);
    var due = s.due_state === 'over' ? 'пополнить!' : s.due_state === 'soon' ? 'скоро пополнить' : '';
    var h = '<details class="sim' + (s.status === 'bad' ? ' is-bad' : s.status === 'warn' ? ' is-warn' : '') + '" data-k="' + s.key + '"' + (opened[s.key] ? ' open' : '') + '>' +
      '<summary class="sim-top"><span class="dot ' + s.status + '" aria-hidden="true"></span>' +
      '<span class="sim-tt"><span class="sim-name">' + esc(s.name) + '</span>' +
      (phone ? '<span class="sim-phone">' + esc(phone) + '</span>' : '') + '</span>' +
      '<span class="pill ' + (s.status === 'ok' ? '' : s.status) + '">' + esc(short) + '</span>' +
      (due ? '<span class="pill ' + (s.due_state === 'over' ? 'bad' : 'warn') + '">' + due + '</span>' : '') +
      '<svg class="chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg></summary>' +
      '<div class="sim-body"><div class="sim-sub">' + esc(s.status_text) + ' · ' +
      (s.status === 'idle' && s.tasks.length ? 'нет активных задач' : s.tasks.length ? 'работал ' + esc(s.last) : 'в Telegram пока не используется') + '</div>';
    if (s.problem) h += '<div class="sim-prob' + (s.problem.kind === 'flood' ? ' warn' : '') + '">' + esc(s.problem.text) +
      ' · замечено ' + esc(s.problem.at) + '<br>' + esc(s.problem.task) + '</div>';
    h += '<div class="sim-h">Что делает</div>';
    if (!s.tasks.length) h += '<div class="task"><span class="task-what">Задач нет, номер в запасе</span></div>';
    s.tasks.forEach(function(t){
      h += '<div class="task' + (t.late ? ' late' : '') + '"><span class="task-what">' + esc(t.what) + '</span>' +
        '<span class="task-when">' + esc(t.late ? 'давно: ' + t.last : t.last) + '</span></div>';
    });
    h += '<div class="sim-h">SIM</div>';
    if (s.key === 'own') h += '<div class="drow"><label for="ph_' + s.key + '">Номер</label>' +
      '<input id="ph_' + s.key + '" type="tel" inputmode="tel" placeholder="+375 …" value="' + esc(s.phone_set) + '" data-key="' + s.key + '" data-f="phone"></div>';
    h += '<div class="drow"><label for="c_' + s.key + '">Подключена</label>' +
      '<input id="c_' + s.key + '" type="date" max="' + today() + '" value="' + esc(s.connected) + '" data-key="' + s.key + '" data-f="connected"></div>' +
      '<div class="drow"><label for="t_' + s.key + '">Последнее пополнение</label>' +
      '<input id="t_' + s.key + '" type="date" max="' + today() + '" value="' + esc(s.topup) + '" data-key="' + s.key + '" data-f="topup"></div>' +
      dueHtml(s) +
      '<div class="qactions"><button class="qbtn ok" type="button" data-top="' + s.key + '">' + P.icon('plus') + 'Пополнил сегодня</button></div>';
    return h + '</div></details>';
  }

  function render(list){
    $('list').innerHTML = list.map(card).join('');
    var bad = list.filter(function(s){ return s.status === 'bad'; }).map(function(s){ return s.name; });
    var soon = list.filter(function(s){ return s.due_state === 'soon' || s.due_state === 'over'; });
    var noDates = list.filter(function(s){ return !s.due; }).length;
    var parts = [list.length + ' номеров'];
    if (bad.length) parts.push('проблема: ' + bad.join(', '));
    soon.forEach(function(s){ parts.push('пополнить ' + s.name + ' до ' + dmy(s.due)); });
    if (noDates) parts.push('без дат: ' + noDates);
    $('sum').textContent = parts.join(' · ');
  }

  function load(){
    P.api('/api/sims').then(render).catch(function(e){ $('list').innerHTML = '<div class="error">' + esc(e.message || e) + '</div>'; });
  }

  function save(key, body, btn){
    P.busy(btn, true);
    return P.api('/api/sims/' + key, body).then(function(list){ render(list); P.haptic('success'); P.toast('Сохранено'); })
      .catch(function(e){ P.toast(e.message || 'Не сохранилось', true); load(); })
      .then(function(){ P.busy(btn, false); });
  }

  function bind(){
    $('list').addEventListener('toggle', function(ev){
      var d = ev.target; if (d.dataset && d.dataset.k) { opened[d.dataset.k] = d.open; if (d.open) P.haptic('light'); }
    }, true);
    $('list').addEventListener('change', function(ev){
      var el = ev.target;
      if (!el.dataset || !el.dataset.key) return;
      var b = {}; b[el.dataset.f] = el.value || '';
      save(el.dataset.key, b, null);
    });
    $('list').addEventListener('click', function(ev){
      var btn = ev.target.closest('[data-top]');
      if (!btn) return;
      save(btn.dataset.top, { topup_today: true }, btn);
    });
  }

  P.boot({ back: true, onReady: function(){ bind(); load(); } });
})();
