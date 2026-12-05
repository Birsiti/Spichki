/* изменено 2026-09-28 01:20 */
/* ============================================================
   Пульт ДронНовостей: очередь «Техники» на сегодня, резерв, опубликованное, отсеянное,
   настройки (времена = постов в день, час сбора, отбор, резерв, хэштеги).
   API — /api/drones* (admin/app.py → admin/drones_db.py → ~/dronenews/dronenews.db).
   Пульт сам ничего не публикует: ставит флаги, прогон ДронНовостей подхватывает их ≤ 5 минут.
   ============================================================ */
(function(){
  var P = Pult, $ = P.$, esc = P.esc;
  var state = null;
  var showAll = { reserve: false, archive: false, rejected: false, hold: false };
  var LIMIT = 5;
  var audPeriod = (function(){ try { return localStorage.getItem('drones_aud_period') || '30'; } catch(e){ return '30'; } })();

  function media(m){
    if (!m) return '';
    var out = [];
    if (m.photo) out.push('<span class="m">' + P.icon('photo') + m.photo + '</span>');
    if (m.video) out.push('<span class="m">' + P.icon('video') + m.video + (m.big ? ' <span title="больше 50 МБ — через склад">·&nbsp;большое</span>' : '') + '</span>');
    return out.join('');
  }
  function tags(list){ return (list || []).map(function(t){ return '<span class="tag">' + esc(t) + '</span>'; }).join(''); }
  function score(s){ return s ? '<span class="qscore' + (s >= 7 ? ' hi' : '') + '" title="оценка интереса 1–10">' + s + '/10</span>' : ''; }

  function btn(action, key, label, ico, cls){
    return '<button class="qbtn ' + (cls || '') + '" type="button" data-act="' + action + '" data-key="' + esc(key) + '">' +
      P.icon(ico) + label + '</button>';
  }

  function card(it, kind){
    var head = kind === 'queue' ? '<span class="qtime">' + P.fmtTime(it.publish_at) + '</span>' : score(it.score);
    var meta = [media(it.media), tags(it.tags)];
    if (kind === 'queue') meta.unshift(score(it.score));
    if (kind === 'published') meta.push('<span class="m">' + P.icon('clock') + esc(P.fmtWhen(it.published_at)) + '</span>');
    var h = '<div class="qcard' + (it.status === 'failed' ? ' is-failed' : '') + '">' +
      '<div class="qtop">' + head + '<div class="qtitle">' + esc(it.title || '(без заголовка)') + '</div></div>' +
      '<div class="qmeta">' + meta.join('') + '</div>';
    if (kind === 'archive' && it.source_date) meta.push('<span class="m">' + P.icon('clock') + esc(P.fmtWhen(it.source_date).replace(/ \d\d:\d\d$/, '')) + '</span>');
    if (it.reason && (kind === 'rejected' || kind === 'reserve' || kind === 'archive' || kind === 'hold')) h += '<div class="qreason">' + esc(reasonText(it)) + '</div>';
    if (it.status === 'failed' || (kind === 'published' && it.error)) h += '<div class="qerror">' + esc(it.error || 'не опубликован') + '</div>';
    if (it.preview) {
      h += '<button class="qtoggle" type="button" data-toggle aria-expanded="false">Текст поста</button>' +
           '<div class="qdetail">' + esc(it.preview) + (it.preview.length >= 400 ? '…' : '') + '</div>';
    }
    var acts = '';
    if (kind === 'queue') acts = btn('publish_now', it.unit_key, 'Сейчас', 'send', 'primary') + btn('remove', it.unit_key, 'Убрать', 'trash', 'danger');
    if (kind === 'reserve' || kind === 'archive') acts = btn('schedule', it.unit_key, 'В очередь', 'plus', 'ok') + btn('publish_now', it.unit_key, 'Сейчас', 'send', 'primary') +
                                   btn('remove', it.unit_key, 'Убрать', 'trash', 'danger');
    if (kind === 'rejected') acts = btn('restore', it.unit_key, 'Вернуть в резерв', 'undo', '');
    if (kind === 'hold') acts = btn('approve', it.unit_key, 'Разрешить', 'plus', 'ok') + btn('remove', it.unit_key, 'Убрать', 'trash', 'danger');
    if (acts) h += '<div class="qactions">' + acts + '</div>';
    return h + '</div>';
  }
  function reasonText(it){
    var r = it.reason || '';
    if (it.status === 'removed') return 'Убран из очереди вручную';
    if (it.status === 'expired') return 'Не дождался слота' + (r ? ' · ' + r : '');
    return r;
  }

  function list(elId, items, kind, emptyText, key){
    var el = $(elId);
    if (!items.length) { el.innerHTML = '<div class="empty">' + emptyText + '</div>'; return; }
    var shown = key && !showAll[key] ? items.slice(0, LIMIT) : items;
    var html = shown.map(function(it){ return card(it, kind); }).join('');
    if (key && items.length > LIMIT) {
      html += '<button class="list-more" type="button" data-more="' + key + '">' +
        (showAll[key] ? 'Свернуть' : 'Ещё ' + (items.length - LIMIT)) + '</button>';
    }
    el.innerHTML = html;
  }

  // ---------- график участников группы (SVG руками, как у Будни) ----------
  function audienceChart(){
    var all = state.audience || [];
    var rows = audPeriod === 'all' ? all : all.slice(-parseInt(audPeriod, 10));
    seg('audSeg', audPeriod);
    if (!all.length) {
      $('audNow').textContent = '–'; $('audDelta').textContent = '';
      $('audChart').innerHTML = '<div class="chart-empty">Данных пока нет — первая точка появится в течение часа.</div>';
      return;
    }
    var now = all[all.length - 1].members, d = now - rows[0].members;
    $('audNow').textContent = now;
    $('audDelta').textContent = (d > 0 ? '+' : d < 0 ? '−' : '±') + Math.abs(d);
    $('audDelta').className = 'chart-delta ' + (d > 0 ? 'up' : d < 0 ? 'down' : 'flat');
    $('audDelta').title = 'изменение за период';
    if (rows.length < 2) { $('audChart').innerHTML = '<div class="chart-empty">Пока одна точка — линия появится со второго дня.</div>'; return; }
    var W = 300, H = 110, L = 24, R = 6, T = 8, B = 92;
    var vals = rows.map(function(r){ return r.members; });
    var lo = Math.min.apply(null, vals), hi = Math.max.apply(null, vals);
    if (hi - lo < 4) { lo = Math.max(0, lo - 2); hi = lo + 4; }
    var x = function(i){ return L + (W - L - R) * i / (rows.length - 1); };
    var y = function(v){ return B - (B - T) * (v - lo) / (hi - lo); };
    var pts = rows.map(function(r, i){ return x(i).toFixed(1) + ',' + y(r.members).toFixed(1); });
    var p = [];
    [lo, Math.round((lo + hi) / 2), hi].forEach(function(v){
      p.push('<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + y(v).toFixed(1) + '" y2="' + y(v).toFixed(1) + '"/>');
      p.push('<text class="lbl lbl-y" x="' + (L - 4) + '" y="' + (y(v) + 3).toFixed(1) + '">' + v + '</text>');
    });
    p.push('<polygon class="area" points="' + x(0).toFixed(1) + ',' + B + ' ' + pts.join(' ') + ' ' + x(rows.length - 1).toFixed(1) + ',' + B + '"/>');
    p.push('<polyline class="line" points="' + pts.join(' ') + '"/>');
    p.push('<circle class="dot" r="3" cx="' + x(rows.length - 1).toFixed(1) + '" cy="' + y(now).toFixed(1) + '"/>');
    var fmt = function(day){ var s = day.split('-'); return s[2] + '.' + s[1]; };
    [0, Math.floor((rows.length - 1) / 2), rows.length - 1].forEach(function(i, k, arr){
      if (k && i === arr[k - 1]) return;
      p.push('<text class="lbl lbl-x" x="' + x(i).toFixed(1) + '" y="' + (H - 4) + '">' + fmt(rows[i].day) + '</text>');
    });
    $('audChart').innerHTML = '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Участники группы: ' +
      rows[0].members + ' → ' + now + ' за период">' + p.join('') + '</svg>';
  }

  function render(){
    var s = state.settings, st = state.stats;
    var act = $('activeToggle');
    act.classList.toggle('is-paused', !s.active);
    $('activeLabel').textContent = s.active ? 'Публикация' : 'На паузе';
    act.setAttribute('aria-pressed', s.active ? 'true' : 'false');

    var hb = state.heartbeat, parts = [];
    parts.push('Сбор в ' + ('0' + s.collect_hour).slice(-2) + ':00');
    if (s.last_collect_date) parts.push('последний ' + s.last_collect_date.split('-').reverse().slice(0, 2).join('.'));
    if (s.collect_requested) parts.push('сбор запрошен — ≤ 5 мин');
    parts.push(hb ? 'прогон ' + P.fmtAgo(hb.beat_at) : 'прогонов ещё не было');
    var stale = !hb || (Date.now() - new Date(hb.beat_at.replace(' ', 'T') + 'Z').getTime()) > 20 * 60000;
    $('statusLine').textContent = (stale ? 'Прогон давно не отзывался · ' : '') + parts.join(' · ');
    $('statusLine').classList.toggle('warn', stale);

    $('stTotal').textContent = (st.counts && st.counts.published) || 0;
    $('stReserve').textContent = st.reserve;
    $('stArchive').textContent = st.archive;

    $('queueCount').textContent = state.queue.length ? state.queue.length : '';
    $('reserveCount').textContent = state.reserve.length ? state.reserve.length : '';
    $('archiveCount').textContent = state.archive.length ? state.archive.length : '';
    var hold = state.hold || [];
    $('holdBlock').classList.toggle('hidden', !hold.length);
    $('holdCount').textContent = hold.length || '';
    if (hold.length) list('hold', hold, 'hold', '', 'hold');
    $('rejectedCount').textContent = state.rejected.length ? state.rejected.length : '';
    list('queue', state.queue, 'queue', s.active ? 'На сегодня в очереди ничего — в свободные слоты сами встанут лучшие из резерва, а если его нет — из архива. Или нажми «В очередь».' : 'Публикация на паузе.');
    list('reserve', state.reserve, 'reserve', 'Резерв пуст.', 'reserve');
    list('archive', state.archive, 'archive', 'Архив пуст — разовый прогон старой ленты: fetch_and_post.py --archive 500.', 'archive');
    list('published', state.published, 'published', 'Пока ничего не опубликовано.');
    list('rejected', state.rejected, 'rejected', 'Ничего не отсеяно.', 'rejected');
    renderSettings();
    audienceChart();
  }

  function renderSettings(){
    var s = state.settings;
    var n = s.publish_times.length;
    $('timesHint').textContent = n ? (n + ' ' + plural(n, 'пост', 'поста', 'постов') + ' в день.') : 'Времён нет — публикаций не будет.';
    $('timesChips').innerHTML = s.publish_times.map(function(t){
      return '<span class="chip-x mono">' + esc(t) + '<button type="button" data-rmtime="' + esc(t) + '" aria-label="Убрать ' + esc(t) + '">' + P.icon('x') + '</button></span>';
    }).join('');
    $('tagChips').innerHTML = s.hashtags.map(function(t){
      return '<span class="chip-x">' + esc(t) + '<button type="button" data-rmtag="' + esc(t) + '" aria-label="Убрать ' + esc(t) + '">' + P.icon('x') + '</button></span>';
    }).join('');
    $('collectHour').value = String(s.collect_hour);
    seg('filterSeg', s.filter);
    seg('reserveSeg', String(s.reserve_days));
  }
  function seg(id, v){ $(id).querySelectorAll('button').forEach(function(b){ var on = b.dataset.v === v; b.classList.toggle('is-on', on); b.setAttribute('aria-checked', on); }); }
  function plural(n, a, b, c){ var m = n % 10, h = n % 100; return (m === 1 && h !== 11) ? a : (m >= 2 && m <= 4 && (h < 12 || h > 14)) ? b : c; }

  function load(){
    return P.api('/api/drones').then(function(d){ state = d; render(); })
      .catch(function(e){ $('statusLine').textContent = e.message; $('statusLine').classList.add('warn'); });
  }
  function save(patch, okMsg, btnEl){
    P.busy(btnEl, true);
    return P.api('/api/drones/settings', patch).then(function(d){ state = d; render(); P.toast(okMsg || 'Сохранено'); })
      .catch(function(e){ P.toast(e.message, true); }).then(function(){ P.busy(btnEl, false); });
  }

  var CONFIRM = {
    remove: 'Убрать пост? В слот встанет следующий из резерва.',
    publish_now: 'Опубликовать в «Технику» в ближайшие 5 минут?'
  };
  var DONE = { remove: 'Убрано', restore: 'Вернул в резерв', schedule: 'Поставил в очередь', publish_now: 'Уйдёт в течение 5 минут',
    approve: 'Разрешено — пост встанет в очередь как обычно' };

  function onClick(e){
    var b = e.target.closest('button'); if (!b) return;
    if (b.hasAttribute('data-toggle')) {
      var d = b.nextElementSibling, open = !d.classList.contains('open');
      d.classList.toggle('open', open); b.setAttribute('aria-expanded', open); b.textContent = open ? 'Скрыть текст' : 'Текст поста';
      return;
    }
    if (b.dataset.more) { showAll[b.dataset.more] = !showAll[b.dataset.more]; render(); return; }
    if (b.dataset.act) {
      var act = b.dataset.act, key = b.dataset.key;
      (CONFIRM[act] ? P.confirmAsync(CONFIRM[act]) : Promise.resolve(true)).then(function(ok){
        if (!ok) return;
        P.busy(b, true);
        P.api('/api/drones/item', { unit_key: key, action: act })
          .then(function(d){ state = d; render(); P.toast(DONE[act] || 'Готово'); })
          .catch(function(err){ P.toast(err.message, true); P.busy(b, false); });
      });
      return;
    }
    if (b.dataset.rmtime) {
      var t = b.dataset.rmtime;
      save({ publish_times: state.settings.publish_times.filter(function(x){ return x !== t; }) }, 'Время ' + t + ' убрано', b);
      return;
    }
    if (b.dataset.rmtag) {
      var tag = b.dataset.rmtag;
      if (state.settings.hashtags.length <= 1) { P.toast('Нужен хотя бы один хэштег', true); return; }
      save({ hashtags: state.settings.hashtags.filter(function(x){ return x !== tag; }) }, tag + ' убран', b);
    }
  }

  function bind(){
    document.getElementById('app').addEventListener('click', onClick);
    $('collectIco').innerHTML = P.icon('refresh');
    $('activeToggle').addEventListener('click', function(){
      var on = !state.settings.active;
      (on ? Promise.resolve(true) : P.confirmAsync('Поставить публикацию на паузу? Сбор продолжится, посты подождут.'))
        .then(function(ok){ if (ok) save({ active: on }, on ? 'Публикация включена' : 'Публикация на паузе', $('activeToggle')); });
    });
    $('collectBtn').addEventListener('click', function(){
      var b = $('collectBtn'); P.busy(b, true);
      P.api('/api/drones/collect', {}).then(function(d){ state = d; render(); P.toast('Соберу в течение 5 минут'); })
        .catch(function(e){ P.toast(e.message, true); }).then(function(){ P.busy(b, false); });
    });
    $('timeAdd').addEventListener('click', function(){
      var v = $('timeInput').value;
      if (!v) { P.toast('Выбери время', true); return; }
      if (state.settings.publish_times.indexOf(v) >= 0) { P.toast(v + ' уже есть', true); return; }
      save({ publish_times: state.settings.publish_times.concat([v]) }, 'Добавлено ' + v, $('timeAdd'));
    });
    $('tagAdd').addEventListener('click', function(){
      var v = $('tagInput').value.trim();
      if (!v) { P.toast('Впиши хэштег', true); return; }
      save({ hashtags: state.settings.hashtags.concat([v]) }, 'Хэштег добавлен', $('tagAdd'))
        .then(function(){ $('tagInput').value = ''; });
    });
    var sel = $('collectHour');
    for (var h = 0; h < 24; h++) sel.insertAdjacentHTML('beforeend', '<option value="' + h + '">' + ('0' + h).slice(-2) + ':00</option>');
    sel.addEventListener('change', function(){ save({ collect_hour: parseInt(sel.value, 10) }, 'Сбор в ' + ('0' + sel.value).slice(-2) + ':00'); });
    $('filterSeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      save({ filter: b.dataset.v }, b.dataset.v === 'all' ? 'Публикуется всё, кроме рекламы' : 'Отбирает модель');
    });
    $('reserveSeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      save({ reserve_days: parseInt(b.dataset.v, 10) }, 'Резерв: ' + b.textContent);
    });
    $('audSeg').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b) return;
      audPeriod = b.dataset.v; try { localStorage.setItem('drones_aud_period', audPeriod); } catch(err){}
      audienceChart();
    });
    document.addEventListener('visibilitychange', function(){ if (!document.hidden) load(); });
  }

  P.boot({ back: true, onReady: function(){ bind(); load(); } });
})();
