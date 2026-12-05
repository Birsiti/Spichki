/* изменено 2026-11-03 17:00 */
/* ============================================================
   Пульт TaxiChat_BY: очередь постов в канал «Такси РБ» (сейчас/отменить), что ушло сегодня,
   срезы дня, каналы-источники, настройки (часовые посты, сводка дня и её час, порог срочного,
   время на отмену). API — /api/taxi* (admin/app.py → admin/taxi_db.py → taxidigest.db).
   Публикует секретарь Spihki (очередь проверяется раз в 30 с), настройки TaxiChat_BY читает
   сам на каждом прогоне (cfg_* в settings).
   ============================================================ */
(function(){
  var P = Pult, $ = P.$, esc = P.esc;
  var state = null, openSlices = {}, openPosts = {};
  var pendingLoad = null;
  var audPeriod = (function(){ try { return localStorage.getItem('taxi_aud_period') || '30'; } catch(e){ return '30'; } })();

  function tensionBadge(t){
    if (t == null) return '';
    return '<span class="tension' + (t >= 7 ? ' hi' : t >= 5 ? ' mid' : '') + '" title="напряжённость 1–10">' + t + '/10</span>';
  }
  function hm(iso){ var m = String(iso || '').match(/T(\d\d:\d\d)/); return m ? m[1] : ''; }  // from_at/to_at — уже Минск
  function firstLine(t){ return String(t || '').split('\n')[0]; }

  function postCard(p, kind){
    var open = !!openPosts[p.id];
    var top = kind === 'queue'
      ? '<span class="qtime">' + (String(p.publish_at).indexOf('9999') === 0 ? 'Вручную' : 'Авто ' + P.fmtTime(p.publish_at)) +
        '</span><div class="qtitle">' + esc(firstLine(p.text)) + '</div>'
      : '<span class="qtime">' + P.fmtTime(p.created_at) + '</span><div class="qtitle">' + esc(firstLine(p.text)) + '</div>' +
        '<span class="badge ' + (p.status === 'published' ? 'ok' : 'off') + '">' + (p.status === 'published' ? 'в канале' : 'отменён') + '</span>';
    var body = String(p.text || '').split('\n').slice(1).join('\n').trim();
    var h = '<div class="qcard"><div class="qtop">' + top + '</div>';
    if (body) {
      h += '<div class="post-text' + (open ? '' : ' clamp') + '">' + esc(body) + '</div>' +
           '<button class="qtoggle" type="button" data-post="' + p.id + '" aria-expanded="' + open + '">' + (open ? 'Свернуть' : 'Весь текст') + '</button>';
    }
    if (kind === 'queue') {
      h += '<div class="qactions">' +
        '<button class="qbtn primary" type="button" data-act="publish_now" data-id="' + p.id + '">' + P.icon('send') + 'Сейчас</button>' +
        '<button class="qbtn danger" type="button" data-act="cancel" data-id="' + p.id + '">' + P.icon('x') + 'Отменить</button></div>';
    }
    return h + '</div>';
  }

  function sliceCard(s){
    var open = !!openSlices[s.id];
    var h = '<div class="qcard"><div class="qtop">' + tensionBadge(s.tension) +
      '<div class="qtitle">' + esc(hm(s.from_at)) + '–' + esc(hm(s.to_at)) + ' · ' + s.message_count + ' сообщ.' +
      (s.alert ? ' · <span style="color:var(--danger)">срочное</span>' : '') + '</div></div>';
    if (s.tension_note) h += '<div class="qreason">' + esc(s.tension_note) + '</div>';
    if (s.items && s.items.length) {
      if (open) {
        h += '<ul class="slice-items">' + s.items.map(function(i){
          return '<li><b>' + esc(i.section) + ':</b> ' + esc(i.text) + '</li>'; }).join('') + '</ul>';
      }
      h += '<button class="qtoggle" type="button" data-slice="' + s.id + '" aria-expanded="' + open + '">' +
        (open ? 'Свернуть' : 'Что обсуждали · ' + s.items.length) + '</button>';
    }
    return h + '</div>';
  }

  function plural(n, a, b, c){ var m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; }
  var counted = false;
  function countTo(el, to){                       // число разгоняется только при первом открытии
    if (counted || matchMedia('(prefers-reduced-motion: reduce)').matches) { el.textContent = to; return; }
    counted = true;
    var t0 = performance.now(), ms = 900;
    (function step(t){ var p = Math.min(1, (t - t0) / ms); el.textContent = Math.round(to * (1 - Math.pow(1 - p, 3))); if (p < 1) requestAnimationFrame(step); })(t0);
    setTimeout(function(){ el.textContent = to; }, ms + 100);
  }

  function toggleCard(id, on, labelOn, labelOff){
    var el = $(id);
    el.classList.toggle('is-paused', !on);
    el.setAttribute('aria-pressed', on ? 'true' : 'false');
    el.querySelector('.status-title').textContent = on ? labelOn : labelOff;
  }

  // ---------- график подписчиков канала (SVG руками, как в пульте дронов) ----------
  function audienceChart(){
    var all = state.audience || [];
    var rows = audPeriod === 'all' ? all : all.slice(-parseInt(audPeriod, 10));
    var bu = state.bot_users || [], bots = bu.length === all.length ? (audPeriod === 'all' ? bu : bu.slice(-parseInt(audPeriod, 10))) : [];
    seg('audSeg', audPeriod);
    if (!all.length) {
      $('audNow').textContent = '–'; $('audDelta').textContent = '';
      $('audChart').innerHTML = '<div class="chart-empty">Данных пока нет — первая точка появится со следующим прогоном.</div>';
      return;
    }
    var now = all[all.length - 1].members, d = now - rows[0].members;
    $('audNow').textContent = now;
    $('audDelta').textContent = (d > 0 ? '+' : d < 0 ? '−' : '±') + Math.abs(d);
    $('audDelta').className = 'chart-delta ' + (d > 0 ? 'up' : d < 0 ? 'down' : 'flat');
    $('audDelta').title = 'изменение за период';
    if (rows.length < 2) { $('audChart').innerHTML = '<div class="chart-empty">Пока одна точка — линия появится со второго дня.</div>'; return; }
    var W = 300, H = 110, L = 28, R = 6, T = 8, B = 92;
    var vals = rows.map(function(r){ return r.members; }).concat(bots);   // ось общая: канал и бот в одном масштабе
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (hi - lo < 4) { lo = Math.max(0, lo - 2); hi = lo + 4; }
    var x = function(i){ return L + (W - L - R) * i / (rows.length - 1); };
    var y = function(v){ return B - (B - T) * (v - lo) / (hi - lo); };
    var pts = rows.map(function(r, i){ return x(i).toFixed(1) + ',' + y(r.members).toFixed(1); });
    var p = [];
    // 03.11 (владелец): подписи оси — не «0 / середина / максимум», а данные: сверху бот сейчас, посередине канал сейчас,
    // внизу оба значения на начало периода; каждая подпись стоит на высоте своей линии и красится в цвет линии
    var hasBot = bots.length === rows.length;
    var labs = [{ v: now, c: 'ch' }, { v: rows[0].members, c: 'ch' }];
    if (hasBot) labs.push({ v: bots[bots.length - 1], c: 'bot' }, { v: bots[0], c: 'bot' });
    labs.sort(function(a, b){ return y(a.v) - y(b.v); });
    var lastY = -99, seen = {};
    labs.forEach(function(l){
      var yy = y(l.v), k = l.c + l.v;
      if (seen[k]) return; seen[k] = 1;
      if (yy - lastY < 9) yy = lastY + 9;   // подписи близких значений не налезают друг на друга
      lastY = yy;
      p.push('<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(l.v).toFixed(1) + '" y2="' + y(l.v).toFixed(1) + '"/>');
      p.push('<text class="lbl lbl-y lbl-' + l.c + '" x="' + (L - 4) + '" y="' + (yy + 3).toFixed(1) + '">' + l.v + '</text>');
    });
    p.push('<polygon class="area" points="' + x(0).toFixed(1) + ',' + B + ' ' + pts.join(' ') + ' ' + x(rows.length - 1).toFixed(1) + ',' + B + '"/>');
    p.push('<polyline class="line" points="' + pts.join(' ') + '"/>');
    p.push('<circle class="dot" r="3" cx="' + x(rows.length - 1).toFixed(1) + '" cy="' + y(now).toFixed(1) + '"/>');
    if (bots.length === rows.length) {   // 27.10: линия бота — синяя (люди, запустившие приложение)
      p.push('<polyline class="line-bot" points="' + bots.map(function(v, i){ return x(i).toFixed(1) + ',' + y(v).toFixed(1); }).join(' ') + '"/>');
      p.push('<circle class="dot-bot" r="3" cx="' + x(rows.length - 1).toFixed(1) + '" cy="' + y(bots[bots.length - 1]).toFixed(1) + '"/>');
    }
    var lg = $('audLegend'); if (lg) { lg.hidden = bots.length !== rows.length; $('audBotNow').textContent = bots.length ? bots[bots.length - 1] : ''; }
    var fmt = function(day){ var s = day.split('-'); return s[2] + '.' + s[1]; };
    [0, Math.floor((rows.length - 1) / 2), rows.length - 1].forEach(function(i, k, arr){
      if (k && i === arr[k - 1]) return;
      p.push('<text class="lbl lbl-x" x="' + x(i).toFixed(1) + '" y="' + (H - 4) + '">' + fmt(rows[i].day) + '</text>');
    });
    $('audChart').innerHTML = '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Подписчики канала: ' +
      rows[0].members + ' → ' + now + ' за период">' + p.join('') + '</svg>';
  }

  // ---------- источники (2026-10-08): экран по кнопке в шапке, как у «Аренды»; не читается — красным ----------
  var srcOpen = false, srcGroups = {};   // раскрытые блоки номеров
  var SRC_COPY = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg>';
  function utc(ts){ ts = String(ts || ''); return !ts ? '' : /[zZ]|[+-]\d\d:?\d\d$/.test(ts) ? ts : ts.replace(' ', 'T') + 'Z'; }
  function prettyPhone(p){ var d = String(p || '').replace(/\D/g, ''); return d.length === 12 ? '+' + d.slice(0, 3) + ' ' + d.slice(3, 5) + ' ' + d.slice(5, 8) + '-' + d.slice(8, 10) + '-' + d.slice(10) : (p || ''); }
  function whyErr(e){
    e = String(e || '');
    if (/banned|private|lack permission|CHANNEL_PRIVATE/i.test(e)) return 'нет доступа: аккаунт забанили или чат закрыли';
    if (/not found|No user has|Cannot find/i.test(e)) return 'чат не найден: проверь адрес';
    return 'ошибка чтения: ' + e.slice(0, 80);
  }
  function renderSources(){
    var list = state.channels || [], on = list.filter(function(c){ return c.active; });
    var bad = on.filter(function(c){ return c.status === 'error'; }).length;
    var btn = $('txSrcBtn');
    btn.classList.toggle('bad', bad > 0);
    $('txSrcLbl').textContent = 'Источники · ' + on.length + (bad ? ' · не читается ' + bad : '');
    $('chSrcCount').textContent = on.length + ' ' + plural(on.length, 'источник', 'источника', 'источников') + (bad ? ' · не читается ' + bad : '');
    function row(c){
      var num = /^-?\d+$/.test(c.identifier), name = c.title || (num ? 'чат ' + c.identifier : '@' + c.identifier);
      var err = c.active && c.status === 'error', quiet = c.active && c.status === 'ok' && !c.day;
      var dot = !c.active ? 'idle' : err ? 'bad' : (c.status === 'new' || quiet) ? 'warn' : '';
      var sub;
      if (!c.active) sub = 'выключен';
      else if (err) sub = whyErr(c.last_error) + ' · с ' + P.fmtWhen(utc(c.last_error_at));
      else if (c.status === 'new') sub = 'добавлен — прочитаем в ближайший час';
      else sub = 'прочитан ' + P.fmtAgo(utc(c.last_ok_at)) + (c.last_msg_at ? ' · последнее сообщение ' + P.fmtWhen(c.last_msg_at) : '');
      var link = num ? '' : '<span class="ar-src-url"><a class="ar-src-link" href="https://t.me/' + esc(c.identifier) + '" target="_blank" rel="noopener">t.me/' + esc(c.identifier) + '</a>' +
        '<button type="button" class="ar-copy" data-copy="https://t.me/' + esc(c.identifier) + '" aria-label="Скопировать ссылку">' + SRC_COPY + '</button></span>';
      return '<div class="ch-row ar-src' + (c.active ? '' : ' off') + (err ? ' err' : '') + '">' +
        '<span class="ar-dot ' + dot + '" aria-hidden="true"></span>' +
        '<span class="ch-name"><span class="ar-src-title">' + esc(name) + '</span>' + link +
          '<span class="ch-title' + (err ? ' ar-src-err' : '') + '">' + esc(sub) + '</span>' +
          '</span>' +
        '<span class="ar-src-num"><b>' + c.total + '</b><span class="' + (c.day ? 'up' : '') + '">' + (c.day ? '+' + c.day : '0') + ' за сутки</span></span>' +
        (c.active
          ? '<button class="qbtn danger" type="button" data-choff="' + esc(c.identifier) + '" aria-label="Выключить ' + esc(name) + '">' + P.icon('trash') + '</button>'
          : '<button class="qbtn ok" type="button" data-chon="' + esc(c.identifier) + '">Включить</button>') + '</div>';
    }
    // по номеру аккаунта: один раскрывающийся блок на номер, внутри — его чаты; выключенные — отдельным блоком
    var groups = [], byKey = {};
    list.forEach(function(c){
      var k = c.active ? (c.phone || '?') : 'off';
      if (!byKey[k]) { byKey[k] = { key: k, items: [] }; groups.push(byKey[k]); }
      byKey[k].items.push(c);
    });
    groups.sort(function(a, b){ return (a.key === 'off') - (b.key === 'off'); });
    $('channels').innerHTML = groups.length ? groups.map(function(g){
      var nbad = g.items.filter(function(c){ return c.active && c.status === 'error'; }).length;
      var open = !!srcGroups[g.key];
      var title = g.key === 'off' ? 'Выключенные' : g.key === '?' ? 'Номер — узнаем после прогона' : prettyPhone(g.key);
      var sub = g.items.length + ' ' + plural(g.items.length, 'чат', 'чата', 'чатов') + (nbad ? ' · не читается ' + nbad : '');
      return '<div class="tx-acc' + (open ? ' open' : '') + (nbad ? ' bad' : '') + '">' +
        '<button type="button" class="tx-acc-head" data-acc="' + esc(g.key) + '" aria-expanded="' + open + '">' +
          '<span class="tx-acc-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round"><rect x="6" y="2.5" width="12" height="19" rx="2.5"/><path d="M11 18.5h2"/></svg></span>' +
          '<span class="tx-acc-txt"><span class="tx-acc-title">' + esc(title) + '</span><span class="tx-acc-sub">' + esc(sub) + '</span></span>' +
          '<span class="tx-acc-chev" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 9l6 6 6-6"/></svg></span>' +
        '</button>' +
        (open ? '<div class="tx-acc-body">' + g.items.map(row).join('') + '</div>' : '') + '</div>';
    }).join('') : '<div class="empty">Источников нет — добавь первый.</div>';
  }
  function showSources(open){
    srcOpen = open;
    $('paneChats').classList.toggle('src-open', open);
    window.scrollTo(0, 0);
  }

  function render(){
    var s = state.settings, st = state.stats, hb = state.heartbeat;
    toggleCard('postsToggle', s.hourly_posts, 'Посты в канал', 'Посты выкл.');
    toggleCard('dailyToggle', s.daily_enabled, 'Сводка дня', 'Сводка выкл.');

    var parts = ['Прогон каждый час 07–23'];
    parts.push(hb ? 'последний ' + P.fmtAgo(hb.beat_at) : 'прогонов не было');
    if (s.daily_enabled) parts.push('сводка в ' + ('0' + s.daily_hour).slice(-2) + ':00');
    if (s.last_daily_date) parts.push('последняя ' + s.last_daily_date.split('-').reverse().slice(0, 2).join('.'));
    $('statusLine').textContent = parts.join(' · ');

    // герой-карточка (как у «Аренды»): большое число — сообщения в чатах, плитки, статус
    countTo($('stMsgs'), st.messages_today);
    $('stMsgsLbl').textContent = plural(st.messages_today, 'сообщение', 'сообщения', 'сообщений') + ' в чатах сегодня';
    $('stPosts').textContent = st.posts_today;
    $('stPostsLbl').textContent = 'в канале из созданных сегодня';
    $('stTension').innerHTML = st.tension == null ? '–' : st.tension + '<span style="opacity:.5;font-size:15px">/10</span>';
    $('stTensionLbl').textContent = st.tension_at ? 'срез · ' + P.fmtWhen(st.tension_at) : 'последний срез';
    $('stTensionBox').title = st.tension_note || '';
    var tc = st.tension == null ? '#8C949C' : st.tension >= 7 ? '#F2555E' : st.tension >= 5 ? '#F5B301' : '#22C58B';
    $('stTensionIco').style.color = tc; $('stTensionIco').style.background = 'color-mix(in srgb, ' + tc + ' 16%, transparent)';
    var aud = state.audience || [], subs = aud.length ? aud[aud.length - 1].members : null;
    $('txSubs').textContent = subs == null ? '–' : subs;
    $('txSubsLbl').textContent = subs == null ? 'подписчиков' : plural(subs, 'подписчик', 'подписчика', 'подписчиков');
    $('txQueue').textContent = state.queue.length;
    $('txQueueLbl').textContent = state.queue.length ? 'в очереди в канал' : 'очередь пуста';
    var status = window.TaxiOverview ? TaxiOverview.digestStatus(state) : {tone:'warn',label:'не проверено'};
    $('txLive').className = 'ar-live ' + (status.tone === 'ok' ? '' : status.tone);
    $('txLiveText').textContent = status.label;
    if (state.timer && state.timer.next) parts.push('следующий ' + P.fmtWhen(state.timer.next));
    $('statusLine').textContent = parts.join(' · ');
    $('statusLine').classList.remove('warn');
    $('postsToggle').disabled = $('dailyToggle').disabled = false;

    $('queueCount').textContent = state.queue.length || '';
    var manual = state.queue.filter(function(p){ return String(p.publish_at).indexOf('9999') === 0; });
    var auto = state.queue.filter(function(p){ return String(p.publish_at).indexOf('9999') !== 0; });
    $('queue').innerHTML = state.queue.length ? [ [manual,'Ожидают решения'], [auto,'Запланированы автоматически'] ].map(function(g){ return g[0].length ? '<h3 class="tx-list-heading">'+g[1]+ ' · '+g[0].length+'</h3>'+g[0].map(function(p){return postCard(p,'queue');}).join('') : ''; }).join('') : '<div class="empty">Очередь пуста.</div>';
    var published = state.done.filter(function(p){return p.status==='published';}), cancelled = state.done.filter(function(p){return p.status==='cancelled';});
    $('doneCount').textContent = published.length + ' опубликовано';
    $('done').innerHTML = (published.length ? published.map(function(p){ return postCard(p, 'done'); }).join('') : '<div class="empty">Сегодня в канал ещё ничего не ушло.</div>') + (cancelled.length ? '<h3 class="tx-list-heading">Отменено · '+cancelled.length+'</h3>'+cancelled.map(function(p){return postCard(p,'done');}).join('') : '');
    $('slicesCount').textContent = state.slices.length || '';
    $('slices').innerHTML = state.slices.length ? state.slices.map(sliceCard).join('')
      : '<div class="empty">Сегодня срезов ещё не было.</div>';

    renderSources();

    var tg = state.targets || [];
    $('targets').innerHTML = tg.map(function(c){
      var sub = c.title || '';
      if (c.active) sub += (sub ? ' · ' : '') + (c.last_sent_at ? 'последняя отправка ' + String(c.last_sent_at).slice(0, 16).replace('T', ' ') + ' UTC' : 'с ' + String(c.from_at).slice(0, 10) + ', пока не отправляли');
      return '<div class="ch-row' + (c.active ? '' : ' off') + '"><span class="ch-name">' +
        (/^-?\d+$/.test(c.identifier) ? '' : '@') + esc(c.identifier) +
        (sub ? '<span class="ch-title">' + esc(sub) + '</span>' : '') + '</span>' +
        (c.active
          ? '<button class="qbtn danger" type="button" data-tgoff="' + esc(c.identifier) + '" aria-label="Не отправлять в ' + esc(c.title || c.identifier) + '">' + P.icon('trash') + '</button>'
          : '<button class="qbtn ok" type="button" data-tgon="' + esc(c.identifier) + '">Включить</button>') + '</div>';
    }).join('');

    $('dailyHour').value = String(s.daily_hour);
    seg('alertSeg', String(s.alert_tension));
    seg('delaySeg', String(s.channel_delay_min));
    audienceChart();
    if (window.TaxiOverview) TaxiOverview.setChats(state);
  }
  function seg(id, v){ $(id).querySelectorAll('button').forEach(function(b){ var on = b.dataset.v === v; b.classList.toggle('is-on', on); b.setAttribute('aria-checked', on); }); }

  function load(){
    if (pendingLoad) return pendingLoad;
    pendingLoad = P.api('/api/taxi').then(function(d){ state = d; render(); })
      .catch(function(e){ $('statusLine').textContent = 'Не удалось обновить данные'; $('statusLine').classList.add('warn'); $('txLive').className='ar-live warn'; $('txLiveText').textContent='нет связи'; $('postsToggle').disabled=$('dailyToggle').disabled=true; if(window.TaxiOverview) TaxiOverview.failed('chats'); })
      .then(function(){ pendingLoad = null; });
    return pendingLoad;
  }
  function save(patch, msg, btn){
    P.busy(btn, true);
    return P.api('/api/taxi/settings', patch).then(function(d){ state = d; render(); P.toast(msg || 'Сохранено'); })
      .catch(function(e){ P.toast(e.message, true); }).then(function(){ P.busy(btn, false); });
  }
  function channels(promise, msg){
    return promise.then(function(){ return load(); }).then(function(){ P.toast(msg); })
      .catch(function(e){ P.toast(e.message, true); });
  }

  function onClick(e){
    var b = e.target.closest('button'); if (!b) return;
    if (b.id === 'txSrcBtn') { P.haptic && P.haptic('light'); showSources(true); return; }
    if (b.id === 'txSrcBack') { showSources(false); return; }
    if (b.dataset.acc) { srcGroups[b.dataset.acc] = !srcGroups[b.dataset.acc]; renderSources(); return; }
    if (b.dataset.copy && !b.closest('#paneArenda')) {
      var u = b.dataset.copy;
      (navigator.clipboard ? navigator.clipboard.writeText(u) : Promise.reject()).then(function(){ P.toast('Ссылка скопирована'); }, function(){ P.toast(u); });
      return;
    }
    if (b.dataset.post) { openPosts[b.dataset.post] = !openPosts[b.dataset.post]; render(); return; }
    if (b.dataset.slice) { openSlices[b.dataset.slice] = !openSlices[b.dataset.slice]; render(); return; }
    if (b.dataset.act) {
      var act = b.dataset.act, id = parseInt(b.dataset.id, 10);
      var q = act === 'cancel' ? 'Отменить пост? В канал он не пойдёт.' : 'Опубликовать в канал сейчас?';
      P.confirmAsync(q).then(function(ok){
        if (!ok) return;
        P.busy(b, true);
        P.api('/api/taxi/post', { id: id, action: act })
          .then(function(d){ state = d; render(); P.toast(act === 'cancel' ? 'Отменён' : 'Уйдёт в течение 30 секунд'); })
          .catch(function(err){ P.toast(err.message, true); P.busy(b, false); });
      });
      return;
    }
    if (b.dataset.choff) {
      var off = b.dataset.choff;
      P.confirmAsync('Выключить источник ' + off + '? История сохранится, включить можно обратно.').then(function(ok){
        if (ok) channels(P.api('/api/taxi/channels/' + encodeURIComponent(off), undefined, 'DELETE'), 'Источник выключен');
      });
      return;
    }
    if (b.dataset.tgoff) {
      var tgo = b.dataset.tgoff;
      P.confirmAsync('Не отправлять сводку в ' + tgo + '? Включить можно обратно.').then(function(ok){
        if (ok) channels(P.api('/api/taxi/targets/' + encodeURIComponent(tgo), undefined, 'DELETE'), 'Сводка туда больше не уйдёт');
      });
      return;
    }
    if (b.dataset.tgon) { channels(P.api('/api/taxi/targets', { identifier: b.dataset.tgon, title: null }), 'Включено: сводка пойдёт со следующей'); return; }
    if (b.dataset.chon) { channels(P.api('/api/taxi/channels', { identifier: b.dataset.chon, title: null }), 'Источник включён'); }
  }

  function bind(){
    $('app').addEventListener('click', onClick);
    $('postsToggle').addEventListener('click', function(){
      var on = !state.settings.hourly_posts;
      (on ? Promise.resolve(true) : P.confirmAsync('Выключить часовые посты и срочное в канал? Сводка дня останется.'))
        .then(function(ok){ if (ok) save({ hourly_posts: on }, on ? 'Посты в канал включены' : 'Посты в канал выключены', $('postsToggle')); });
    });
    $('dailyToggle').addEventListener('click', function(){
      var on = !state.settings.daily_enabled;
      save({ daily_enabled: on }, on ? 'Сводка дня включена' : 'Сводка дня выключена', $('dailyToggle'));
    });
    $('tgAdd').addEventListener('click', function(){
      var v = $('tgInput').value.trim();
      if (!v) { P.toast('Впиши id чата или @username', true); return; }
      channels(P.api('/api/taxi/targets', { identifier: v, title: null }), 'Добавлено: сводка пойдёт со следующей')
        .then(function(){ $('tgInput').value = ''; });
    });
    $('chAdd').addEventListener('click', function(){
      var v = $('chInput').value.trim();
      if (!v) { P.toast('Впиши @username или ссылку', true); return; }
      channels(P.api('/api/taxi/channels', { identifier: v, title: null }), 'Источник добавлен')
        .then(function(){ $('chInput').value = ''; });
    });
    var sel = $('dailyHour');
    for (var h = 0; h < 24; h++) sel.insertAdjacentHTML('beforeend', '<option value="' + h + '">' + ('0' + h).slice(-2) + ':00</option>');
    sel.addEventListener('change', function(){ save({ daily_hour: parseInt(sel.value, 10) }, 'Сводка в ' + ('0' + sel.value).slice(-2) + ':00'); });
    $('alertSeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      save({ alert_tension: parseInt(b.dataset.v, 10) }, 'Срочное — от ' + b.dataset.v + '/10');
    });
    $('audSeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      audPeriod = b.dataset.v; try { localStorage.setItem('taxi_aud_period', audPeriod); } catch(err){}
      audienceChart();
    });
    $('delaySeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      save({ channel_delay_min: parseInt(b.dataset.v, 10) }, 'Время на отмену: ' + b.textContent);
    });
    document.addEventListener('visibilitychange', function(){ if (!document.hidden) load(); });
    setInterval(function(){ if (!document.hidden) load(); }, 60000);
  }

  window.TaxiChats = {reload:load, closeSource:function(){if(srcOpen){showSources(false);return true;}return false;}};
  P.boot({ back: true, onBack:function(){return window.TaxiOverview && TaxiOverview.back();}, onReady: function(){ bind(); load(); } });
})();
