/* изменено 2026-10-13 15:44 */
/* Пульт → Аренда → «Контакты»: все, до кого можно дозвониться или написать (телефон и @username из живых объявлений),
   с пометкой обзвона: звонил / ответил / договорились / не надо. Открывается отдельным экраном по кнопке в шапке.
   Вверху — рассылка приглашений с номера такси (arenda-bot/outreach.py): запуск/пауза, сколько в день, кому, расписание, образец;
   у каждого контакта — статус его приглашения. */
window.ArContacts = (function(){
  var P = Pult, esc = P.esc;
  var ST = { called: 'Звонил', talked: 'Ответил', deal: 'Договорились', no: 'Не надо' };
  var KIND = { car_rent: 'аренда', driver_wanted: 'вакансия', car_sale: 'продажа', driver_seeking: 'ищет работу', partner: 'партнёр' };
  var list = [], filter = 'all', pane = null, back = null, err = '';
  var out = null, outOpen = false, testPhone = '';
  var INV = { queued: 'в очереди', sent: 'отправлено', confirmed: 'подтвердил', declined: 'отказался', failed: 'не дошло', skipped: 'пропущен' };
  var DAYS = ['Пн', 'Вт', 'Ср', 'Чт', 'Пт', 'Сб', 'Вс'];
  function tel(p){ var d = String(p || '').replace(/\D/g, ''); return d.length === 12 ? '+' + d.slice(0, 3) + ' ' + d.slice(3, 5) + ' ' + d.slice(5, 8) + '-' + d.slice(8, 10) + '-' + d.slice(10) : p; }
  function plural(n, a, b, c){ var m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; }
  function match(c, f){
    return f === 'all' ? true : f === 'tg' ? c.tg : f === 'new' ? !c.status
      : f === 'inv' ? !!(c.inv && c.inv.status !== 'queued' && c.inv.status !== 'failed') : f === 'reply' ? !!(c.inv && c.inv.replied) : f === 'conf' ? !!(c.inv && c.inv.status === 'confirmed')
      : f === 'decl' ? !!(c.inv && c.inv.status === 'declined') : false;
  }
  function shown(){ return list.filter(function(c){ return match(c, filter); }); }
  function count(f){ return list.filter(function(c){ return match(c, f); }).length; }
  function copy(t){
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(t);
    return new Promise(function(res, rej){ var a = document.createElement('textarea'); a.value = t; a.style.cssText = 'position:fixed;opacity:0'; document.body.appendChild(a); a.select();
      try { document.execCommand('copy') ? res() : rej(); } catch(e){ rej(e); } a.remove(); });
  }
  function row(c){
    var who = c.nick || (c.tg_user ? String(c.tg_user).toLowerCase() : '');       // ник из объявления, иначе публичный ник из Telegram
    var nick = who && /^[a-z0-9_]{4,}$/.test(who) ? '<a class="ar-ct-nick" href="https://t.me/' + esc(who) + '" data-tg="https://t.me/' + esc(who) + '" target="_blank" rel="noopener">@' + esc(who) + '</a>' : '';
    var head = c.phone
      ? (c.tg ? '<a class="ar-ct-tg" href="' + tgHref(c, who) + '" data-tg="' + tgHref(c, who) + '" aria-label="Написать в Telegram" title="Есть в Telegram">' + TG + '</a>'
             : '<a class="ar-ct-tg ph" href="tel:' + esc(c.phone) + '" aria-label="Позвонить" title="Только звонок">' + PH + '</a>') +
        '<a class="ar-ct-phone" href="tel:' + esc(c.phone) + '">' + esc(tel(c.phone)) + '</a>' +
        '<button type="button" class="ar-copy" data-ct-copy="' + esc(c.phone) + '" aria-label="Скопировать номер">' + COPY + '</button>'
      : nick || '<span class="ar-ct-phone">@' + esc(c.nick) + '</span>';
    var kinds = (c.kinds || []).map(function(k){ return KIND[k] || k; }).join(', ');
    return '<div class="ar-ct' + (c.inv ? ' inv-b-' + c.inv.status : '') + '"><div class="ar-ct-top">' + head +
        '</div>' +
      (c.phone && nick ? '<div class="ar-ct-nickrow">' + nick + '<button type="button" class="ar-copy" data-ct-copy="@' + esc(who) + '" aria-label="Скопировать ник">' + COPY + '</button></div>' : '') +
      '<div class="ar-ct-sub"><b>' + c.cards + ' ' + plural(c.cards, 'карточка', 'карточки', 'карточек') + '</b> · ' + esc(kinds) + ' · ' + esc(c.sample || '') + ' · ' + esc((c.sources || []).join(', ')) + '</div>' +
      (c.inv ? '<div class="ar-ct-inv inv-' + c.inv.status + '">Приглашение: ' + INV[c.inv.status] +
        (c.inv.sent_at && c.inv.status !== 'queued' ? ' · ' + esc(P.fmtWhen(c.inv.sent_at)) : '') + (c.inv.replied ? ' · ответил' : '') + '</div>' : '') +
      '</div>';
  }
  var TG = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="11" fill="#2AABEE"/><path fill="#fff" d="M17.9 7.1l-1.9 9c-.1.6-.5.8-1 .5l-2.8-2.1-1.4 1.3c-.2.2-.3.3-.6.3l.2-2.9 5.3-4.8c.2-.2 0-.3-.4-.1l-6.5 4.1-2.8-.9c-.6-.2-.6-.6.1-.9l10.9-4.2c.5-.2.9.1.7.9z"/></svg>';
  var PH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M5 4h4l2 5-2.5 1.5a11 11 0 005 5L15 13l5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z"/></svg>';
  function tgHref(c, who){ return who && /^[a-z0-9_]{4,}$/.test(who) ? 'https://t.me/' + who : 'tg://resolve?phone=' + String(c.phone).replace(/\D/g, ''); }
  var COPY = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg>';

  // ---------- рассылка приглашений (вверху экрана) ----------
  function hh(n){ return (n < 10 ? '0' : '') + n; }
  function sel(id, from, to, cur){
    var o = ''; for (var i = from; i <= to; i++) o += '<option value="' + i + '"' + (i === cur ? ' selected' : '') + '>' + hh(i) + ':00</option>';
    return '<select id="' + id + '" aria-label="' + id + '">' + o + '</select>';
  }
  function outCard(){
    if (!out) return '';
    var lim = !!out.limited_at, run = !out.paused;
    var badge = lim ? '<span class="badge off">ограничено Telegram</span>' : run ? '<span class="badge ok">работает</span>' : '<span class="badge">на паузе</span>';
    var qb = out.queued.budni || 0, q = out.queued.park + out.queued.private + qb;
    var h = '<div class="card ar-out' + (lim ? ' lim' : '') + '">' +
      '<div class="ar-out-top"><div class="ar-out-ttl"><b>Приглашения владельцам</b> ' + badge + '</div>' +
        '<button type="button" class="qbtn ' + (run ? 'danger' : 'ok') + '" data-out="' + (run ? 'pause' : 'resume') + '">' + (run ? 'Пауза' : 'Запустить') + '</button></div>' +
      (lim ? '<div class="ar-out-warn">Telegram ограничил номер (' + esc(out.limited_why || '?') + ') ' + esc(P.fmtWhen(out.limited_at)) + '. Рассылка остановлена — запускать не раньше чем через сутки.</div>' : '') +
      '<div class="ar-out-line">Сегодня <b>' + out.today + '</b> из ' + out.per_day + ' · в очереди <b>' + q + '</b> (парки ' + out.queued.park + ', частники ' + out.queued.private + (qb ? ', из Будни ' + qb : '') + ')</div>' +
      '<div class="ar-out-line">Отправлено <b>' + (out.sent + out.confirmed + out.declined) + '</b> · подтвердили <b>' + out.confirmed + '</b> · отказались <b>' + out.declined +
        '</b> · ответили <b>' + out.replied + '</b>' + (out.failed ? ' · не дошло <b>' + out.failed + '</b>' : '') + '</div>';
    if (out.recent && out.recent.length) {
      h += '<div class="ar-out-rep">' + out.recent.map(function(r){
        return '<div><span class="nw">' + esc(tel(r.phone)) + '</span> <span class="ar-out-at">' + esc(P.fmtWhen(r.at)) + '</span><br>' + esc(r.text) + '</div>';
      }).join('') + '</div>';
    }
    h += '<button type="button" class="ar-out-more" data-out="more" aria-expanded="' + outOpen + '">Настройки рассылки <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="' + (outOpen ? 'transform:rotate(180deg)' : '') + '"><path d="M6 9l6 6 6-6"/></svg></button>';
    if (outOpen) {
      h += '<div class="ar-out-set">' +
        '<div class="ar-out-row"><span>В день</span><span class="ar-step"><button type="button" class="qbtn" data-out="pd-" aria-label="Меньше">−</button><b>' + out.per_day +
          '</b><button type="button" class="qbtn" data-out="pd+" aria-label="Больше">+</button></span></div>' +
        '<div class="ar-out-row"><span>Кому</span><span class="ar-ct-chips"><button type="button" class="' + (out.segs.indexOf('park') >= 0 ? 'on' : '') + '" data-out="seg-park">Парки</button>' +
          '<button type="button" class="' + (out.segs.indexOf('private') >= 0 ? 'on' : '') + '" data-out="seg-private">Частники</button>' +
          '<button type="button" class="' + (out.segs.indexOf('budni') >= 0 ? 'on' : '') + '" data-out="seg-budni">Из Будни</button></span></div>' +
        '<div class="ar-out-sub">Когда отправлять (время Минска)</div>';
      for (var d = 0; d < 7; d++) {
        var w = out.schedule[String(d)];
        h += '<div class="ar-out-day"><span class="ar-out-dn">' + DAYS[d] + '</span>' +
          (w ? sel('arOutF' + d, 0, 23, w[0]) + '<span>–</span>' + sel('arOutT' + d, 1, 24, w[1]) : '<span class="ar-out-off">выходной</span>') +
          '<button type="button" class="qbtn" data-out="off-' + d + '">' + (w ? 'Выходной' : 'Включить') + '</button></div>';
      }
      h += '<div class="ar-out-sub">Образец приглашения себе</div>' +
        '<div class="add-row"><label class="sr-only" for="arOutPhone">Номер для образца</label>' +
        '<input type="tel" id="arOutPhone" value="' + esc(testPhone) + '" autocomplete="off">' +
        '<button type="button" class="qbtn primary" data-out="test">Отправить</button></div>' +
        '<p class="section-hint">Изменения применяются в течение минуты. Образец придёт в течение минуты.</p></div>';
    }
    return h + '</div>';
  }
  function outAct(b){
    var k = b.dataset.out, body = null, msg = '';
    if (k === 'more') { outOpen = !outOpen; paint(false); return; }
    if (k === 'pause') body = { action: 'pause' };
    else if (k === 'resume') {
      P.confirmAsync(out.limited_at ? 'Telegram недавно ограничивал номер. Запускать, если прошло больше суток?' : 'Запустить рассылку? Приглашения пойдут по расписанию.')
        .then(function(yes){ if (yes) outSend({ action: 'resume' }, b, 'Рассылка запущена'); });
      return;
    }
    else if (k === 'pd-' || k === 'pd+') body = { action: 'per_day', value: Math.max(1, Math.min(60, out.per_day + (k === 'pd+' ? 5 : -5))) };
    else if (k.indexOf('seg-') === 0) {
      var s = k.slice(4), cur = out.segs.slice(), i = cur.indexOf(s);
      if (i >= 0) cur.splice(i, 1); else cur.push(s);
      body = { action: 'segs', value: cur };
    }
    else if (k.indexOf('off-') === 0) {
      var d = +k.slice(4), w = out.schedule[String(d)];
      body = w ? { action: 'day', day: d, off: true } : { action: 'day', day: d, from: 10, to: 17 };
    }
    else if (k === 'test') {
      var inp = document.getElementById('arOutPhone'); testPhone = inp ? inp.value.trim() : testPhone;
      body = { action: 'test', phone: testPhone }; msg = 'Образец придёт в течение минуты';
    }
    if (body) outSend(body, b, msg);
  }
  function outSend(body, b, msg){
    P.busy(b, true);
    P.api('/api/taxi/arenda/outreach', body).then(function(r){ out = r.outreach; if (msg) P.toast(msg); paint(false); })
      .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
  }
  function change(e){
    var t = e.target; if (!pane || !t || !/^arOut[FT]\d$/.test(t.id || '')) return;
    var d = +t.id.slice(-1), f = document.getElementById('arOutF' + d), to = document.getElementById('arOutT' + d);
    outSend({ action: 'day', day: d, from: +f.value, to: +to.value }, t, '');
  }
  function chips(){
    return '<div class="ar-ct-chips" role="tablist">' + [['all', 'Все'], ['tg', 'В Telegram'], ['inv', 'Приглашены'], ['reply', 'Ответили'], ['conf', 'Подтвердили'], ['decl', 'Отказались']].map(function(x){
      return '<button type="button" role="tab" class="' + (filter === x[0] ? 'on' : '') + '" aria-selected="' + (filter === x[0]) + '" data-ct-f="' + x[0] + '">' + x[1] + ' <b>' + count(x[0]) + '</b></button>';
    }).join('') + '</div>';
  }
  function body(){
    var rows = shown();
    return '<div id="arCtList">' + (err ? '<div class="error">' + esc(err) + '</div>' : rows.map(row).join('') || '<div class="empty">Здесь пока пусто.</div>') + '</div>';
  }
  function paint(keepTop){
    if (!pane) return;
    var y = window.scrollY;
    var phones = shown().filter(function(c){ return c.phone; }).length;
    pane.innerHTML = '<button class="ar-back" id="arCtBack" type="button"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>Назад</button>' +
      '<h2 class="section-title">Контакты <span class="count">' + list.length + '</span></h2>' +
      '<p class="section-hint">Телефоны и @username из объявлений в ленте. Рамка — приглашение: жёлтая — отправлено, зелёная — подтвердил, красная — отказался.</p>' +
      outCard() + inv() + owners() + chips() + '<button type="button" class="qbtn primary ar-ct-all" data-ct-copyall="1"' + (phones ? '' : ' disabled') + '>Скопировать номера: ' + phones + '</button>' + body();
    if (!keepTop) window.scrollTo(0, y);
  }
  // приглашённые владельцы (arenda_invites.js) — здесь, над списком контактов (09.10); данные — из общего ответа пульта
  var getData = null, invKey = '';
  function inv(){
    var d = getData && getData();
    invKey = d ? JSON.stringify([d.invites || [], d.owners || null]) : '';
    return (d && d.invites && d.invites.length && window.ArInvites) ? ArInvites.html(d) : '';
  }
  function invChanged(){
    var d = getData && getData();
    if (pane && d && JSON.stringify([d.invites || [], d.owners || null]) !== invKey) paint(false);
  }
  // «Подтвердили номер» (13.10, владелец: «убери с главного в контакты»): свёрнутый блок, внутри — номера с людьми, «Убрать», цифры
  var ownOpen = false;
  function owners(){
    var d = getData && getData(), o = d && d.owners;
    if (!o || !window.ArOwners || !((o.phones || []).length || (o.claims || []).length)) return '';
    var n = (o.phones || []).length, c = (o.claims || []).length, s = o.stats || {};
    var sub = [n + ' ' + plural(n, 'номер', 'номера', 'номеров')];
    if (c) sub.push(c + ' ждут звонка');
    if (s.chats) sub.push('переписок ' + s.chats);
    return '<details class="ar-own-box"' + (ownOpen || c ? ' open' : '') + '><summary>' +
        '<span class="ar-own-box-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l7 3v5c0 4.5-3 8.3-7 10-4-1.7-7-5.5-7-10V6z"/><path d="M9 12l2 2 4-4"/></svg></span>' +
        '<span class="ar-own-box-t">Подтвердили номер<small>' + esc(sub.join(' · ')) + '</small></span>' +
        '<svg class="ar-own-box-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' +
      '</summary><div class="ar-own-box-body">' + ArOwners.html(d, true) + '</div></details>';
  }
  document.addEventListener('toggle', function(e){ if (e.target.classList && e.target.classList.contains('ar-own-box')) ownOpen = e.target.open; }, true);
  var openVersion=0;
  function close(){
    if(!pane)return false;
    ++openVersion; pane=null; var cb=back; back=null; if(cb)cb(); return true;
  }
  function open(p, onBack, dataFn){
    var version=++openVersion;
    pane = p; back = onBack; err = ''; getData = dataFn || null;
    pane.innerHTML = '<div class="ar-skel" aria-label="Загрузка"></div>';
    P.api('/api/taxi/arenda/contacts').then(function(r){ if(version!==openVersion)return; list = r.contacts || []; out = r.outreach || null; paint(true); })
      .catch(function(e){ if(version!==openVersion)return; list = []; err = e.message; paint(true); });
  }
  function click(b){
    if (b.id === 'arCtBack') { P.haptic('light'); return close(); }
    if (!pane) return false;
    if (b.dataset.out) { P.haptic('light'); outAct(b); return true; }
    if (b.dataset.ctF) { P.haptic('select'); filter = b.dataset.ctF; paint(true); return true; }
    if (b.dataset.ctCopy) { copy(b.dataset.ctCopy).then(function(){ P.haptic('light'); P.toast(b.dataset.ctCopy.charAt(0) === '@' ? 'Ник скопирован' : 'Номер скопирован'); }, function(){ P.toast('Не получилось скопировать', true); }); return true; }
    if (b.dataset.ctCopyall) {
      var nums = shown().filter(function(c){ return c.phone; }).map(function(c){ return c.phone; });
      copy(nums.join('\n')).then(function(){ P.haptic('light'); P.toast('Скопировано номеров: ' + nums.length); }, function(){ P.toast('Не получилось скопировать', true); });
      return true;
    }
    if (b.dataset.ctSet) {
      var key = b.dataset.key, c = list.filter(function(x){ return x.key === key; })[0]; if (!c) return true;
      var next = c.status === b.dataset.ctSet ? '' : b.dataset.ctSet;
      P.haptic('light');
      P.api('/api/taxi/arenda/contact', { key: key, status: next })
        .then(function(){ c.status = next; paint(false); })
        .catch(function(e){ P.toast(e.message, true); });
      return true;
    }
    return false;
  }
  return { open: open, close:close, click: click, change: change, invChanged: invChanged, active: function(){ return !!pane; } };
})();
