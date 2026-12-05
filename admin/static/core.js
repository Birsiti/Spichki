/* изменено 2026-10-06 23:00 */
/* ============================================================
   Хаб Spihki — общий рантайм пультов (miniapp-style, «продвинутая схема»):
   Telegram WebApp (ready/expand/тема/haptic/BackButton), переключатель темы-солнышко,
   доступ (initData из Mini App или токен в браузере), api(), тост, confirmAsync().
   Страница подключает этот файл и зовёт Pult.boot({back: true|false, onReady}).
   ============================================================ */
var Pult = (function(){
  var tg = (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData) ? window.Telegram.WebApp : null;
  var MODE_KEY = 'app_mode_override';
  var TOKEN_KEY = 'spihki_admin_token';

  function $(id){ return document.getElementById(id); }
  function esc(s){ return String(s == null ? '' : s).replace(/[&<>"']/g, function(c){
    return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]; }); }

  function haptic(style){
    if (!tg || !tg.HapticFeedback) return;
    try {   // неизвестный стиль Telegram отвергает исключением — из-за этого на телефоне не переключались вкладки
      if (['success','error','warning'].indexOf(style) >= 0) tg.HapticFeedback.notificationOccurred(style);
      else if (style === 'select') tg.HapticFeedback.selectionChanged();
      else tg.HapticFeedback.impactOccurred(['light','medium','heavy','rigid','soft'].indexOf(style) >= 0 ? style : 'light');
    } catch(e){}
  }

  // ---------- тема ----------
  function getModePref(){ try { return localStorage.getItem(MODE_KEY) || 'auto'; } catch(e){ return 'auto'; } }
  function systemScheme(){
    return (tg && tg.colorScheme) ? tg.colorScheme
      : (matchMedia('(prefers-color-scheme: light)').matches ? 'light' : 'dark');
  }
  function applyScheme(){
    var p = getModePref();
    document.documentElement.setAttribute('data-theme', p === 'auto' ? systemScheme() : p);
    if (tg) {
      var s = getComputedStyle(document.documentElement);
      try { tg.setHeaderColor(s.getPropertyValue('--bg').trim()); tg.setBackgroundColor(s.getPropertyValue('--bg').trim()); } catch(e){}
    }
  }
  function bindThemeToggle(){
    var btn = $('themeToggleBtn'), pop = $('themePopover'), seg = $('themeSegmented');
    if (!btn) return;
    function sync(){ seg.querySelectorAll('.segmented-btn').forEach(function(b){ b.classList.toggle('active', b.dataset.value === getModePref()); }); }
    function close(){ pop.hidden = true; btn.setAttribute('aria-expanded', 'false'); }
    btn.addEventListener('click', function(e){ e.stopPropagation(); pop.hidden = !pop.hidden; btn.setAttribute('aria-expanded', String(!pop.hidden)); });
    seg.addEventListener('click', function(e){
      var b = e.target.closest('.segmented-btn'); if (!b) return;
      try { localStorage.setItem(MODE_KEY, b.dataset.value); } catch(err){}
      applyScheme(); sync(); haptic('light');
      setTimeout(close, 250);   // выбрал тему — панель закрывается сама, второй раз жать солнышко не нужно
    });
    document.addEventListener('click', function(e){ if (!pop.hidden && !pop.contains(e.target) && e.target !== btn) close(); });
    document.addEventListener('keydown', function(e){ if (e.key === 'Escape') close(); });
    sync();
  }

  // ---------- доступ и запросы ----------
  function token(){ try { return localStorage.getItem(TOKEN_KEY) || ''; } catch(e){ return ''; } }
  function headers(json){
    var h = {};
    if (json) h['Content-Type'] = 'application/json';
    if (tg) h['X-Tg-Init-Data'] = tg.initData;
    var t = token(); if (t) h['X-Admin-Token'] = t;
    return h;
  }
  function api(path, body, method){
    var opts = body === undefined ? { method: method || 'GET', headers: headers(false) }
      : { method: method || 'POST', headers: headers(true), body: JSON.stringify(body) };
    return fetch(path, opts).then(function(r){
      return r.json().catch(function(){ return {}; }).then(function(data){
        if (!r.ok) {
          var err = new Error((data && data.detail) || ('Ошибка ' + r.status));
          err.status = r.status; throw err;
        }
        return data;
      });
    });
  }
  function checkAccess(){ return api('/api/auth').then(function(d){ return !!d.ok; }).catch(function(){ return false; }); }

  function showGate(onOk){
    var gate = $('gate'); if (!gate) return;
    gate.classList.remove('hidden');
    if (tg) {
      gate.innerHTML = '<h1>Нет доступа</h1><p>Этот пульт открывается только у владельца.</p>';
      return;
    }
    gate.innerHTML = '<h1>Вход в пульт</h1>' +
      '<p>Вставь код доступа (<code>SPIHKI_ADMIN_TOKEN</code>) — сохранится только в этом браузере. ' +
      'Из Telegram (кнопка меню @Spihki_bot) код не нужен.</p>' +
      '<label for="tokenInput" class="set-label">Код доступа</label>' +
      '<input id="tokenInput" type="password" autocomplete="off">' +
      '<button class="qbtn" id="tokenSave" type="button">Войти</button>' +
      '<div class="error hidden" id="tokenErr">Код не подошёл</div>';
    $('tokenSave').addEventListener('click', function(){
      try { localStorage.setItem(TOKEN_KEY, $('tokenInput').value.trim()); } catch(e){}
      checkAccess().then(function(ok){
        if (ok) { gate.classList.add('hidden'); onOk(); }
        else $('tokenErr').classList.remove('hidden');
      });
    });
  }

  // ---------- мелочи UI ----------
  var toastTimer = null;
  function toast(msg, isErr){
    var el = $('toast');
    if (!el) { el = document.createElement('div'); el.id = 'toast'; el.className = 'toast'; el.setAttribute('role', 'status'); el.setAttribute('aria-live', 'polite'); document.body.appendChild(el); }
    el.textContent = msg; el.classList.toggle('err', !!isErr); el.classList.add('show');
    haptic(isErr ? 'error' : 'success');
    clearTimeout(toastTimer); toastTimer = setTimeout(function(){ el.classList.remove('show'); }, 3000);
  }
  function confirmAsync(message){
    return new Promise(function(resolve){
      if (tg && tg.showConfirm && tg.isVersionAtLeast && tg.isVersionAtLeast('6.2')) {
        try { tg.showConfirm(message, resolve); return; } catch(e){}
      }
      resolve(window.confirm(message));
    });
  }
  function busy(btn, on){ if (btn) { btn.disabled = on; btn.setAttribute('aria-busy', on ? 'true' : 'false'); } }

  // времена: ISO → «сегодня 14:00» / «вчера 09:12» / «25.09 18:00» (Минск)
  function minsk(iso){
    if (!iso) return null;
    var s = String(iso); if (!/[zZ]|[+-]\d\d:?\d\d$/.test(s)) s = s.replace(' ', 'T') + 'Z';
    var d = new Date(s); if (isNaN(d)) return null;
    return new Date(d.getTime() + (d.getTimezoneOffset() + 180) * 60000);
  }
  function pad(n){ return ('0' + n).slice(-2); }
  function fmtWhen(iso){
    var d = minsk(iso); if (!d) return '';
    var now = minsk(new Date().toISOString());
    var hm = pad(d.getHours()) + ':' + pad(d.getMinutes());
    var day = Math.round((new Date(now.getFullYear(), now.getMonth(), now.getDate()) - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400000);
    if (day === 0) return 'сегодня ' + hm;
    if (day === 1) return 'вчера ' + hm;
    if (day === -1) return 'завтра ' + hm;
    return pad(d.getDate()) + '.' + pad(d.getMonth() + 1) + ' ' + hm;
  }
  function fmtTime(iso){ var d = minsk(iso); return d ? pad(d.getHours()) + ':' + pad(d.getMinutes()) : ''; }
  function fmtAgo(iso){
    var d = minsk(iso); if (!d) return '';
    var min = Math.round((minsk(new Date().toISOString()) - d) / 60000);
    if (min < 1) return 'только что';
    if (min < 60) return min + ' мин назад';
    if (min < 1440) return Math.round(min / 60) + ' ч назад';
    return fmtWhen(iso);
  }

  var ICONS = {
    photo: '<path d="M4 7h3l2-2h6l2 2h3v12H4z"/><circle cx="12" cy="13" r="3.5"/>',
    video: '<rect x="3" y="6" width="13" height="12" rx="2"/><path d="M16 10l5-3v10l-5-3z"/>',
    send: '<path d="M4 12l16-8-6 16-3-7z"/>',
    trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    x: '<path d="M6 6l12 12M18 6L6 18"/>',
    undo: '<path d="M9 14L4 9l5-5"/><path d="M4 9h10a6 6 0 010 12h-3"/>',
    clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
    refresh: '<path d="M20 11a8 8 0 10-2.3 5.7"/><path d="M20 5v6h-6"/>',
    chevron: '<path d="M9 6l6 6-6 6"/>',
    drone: '<circle cx="5" cy="6" r="2.5"/><circle cx="19" cy="6" r="2.5"/><circle cx="5" cy="18" r="2.5"/><circle cx="19" cy="18" r="2.5"/><rect x="9" y="9" width="6" height="6" rx="1.5"/><path d="M7 8l2 2M17 8l-2 2M7 16l2-2M17 16l-2-2"/>',
    taxi: '<path d="M5 16V11l2-5h10l2 5v5"/><path d="M3 16h18v3H3z"/><circle cx="7.5" cy="16" r="1.5"/><circle cx="16.5" cy="16" r="1.5"/><path d="M10 3h4v3h-4z"/>',
    briefcase: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V4h6v3M3 12h18"/>'
  };
  function icon(name, cls){
    return '<svg class="i ' + (cls || '') + '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" ' +
      'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + (ICONS[name] || '') + '</svg>';
  }

  // ---------- слово не влезло — шрифт меньше, а не перенос посреди слова (владелец, 2026-09-30) ----------
  // Перенос между словами обычный; если одно слово шире плитки (scrollWidth > clientWidth) —
  // уменьшаем шрифт ИМЕННО этого элемента по 0.5px, не ниже 70% исходного.
  var FIT_SEL = '.status-title, .stat-label, .stat-value, .seg button, .qbtn';
  var fitQueued = false;
  function fitWords(){
    fitQueued = false;
    document.querySelectorAll(FIT_SEL).forEach(function(el){
      el.style.fontSize = '';
      if (!el.clientWidth) return;                       // скрыт — посчитаем, когда появится
      var fs = parseFloat(getComputedStyle(el).fontSize), min = fs * 0.7, guard = 0;
      while (el.scrollWidth > el.clientWidth + 1 && fs > min && guard++ < 30) {
        fs -= 0.5; el.style.fontSize = fs + 'px';
      }
    });
  }
  function queueFit(){ if (!fitQueued) { fitQueued = true; requestAnimationFrame(fitWords); } }
  function watchFit(){
    // перерисовки пультов идут в разных местах — ловим любые изменения DOM и ширины окна
    new MutationObserver(queueFit).observe(document.body, { childList: true, subtree: true, characterData: true });
    window.addEventListener('resize', queueFit);
    if (document.fonts && document.fonts.ready) document.fonts.ready.then(queueFit);  // шрифты грузятся позже
    queueFit();
  }

  // ---------- старт страницы ----------
  function boot(opts){
    watchFit();
    opts = opts || {};
    if (tg) {
      tg.ready(); tg.expand();
      document.documentElement.classList.add('in-tg');
      tg.onEvent && tg.onEvent('themeChanged', function(){ if (getModePref() === 'auto') applyScheme(); });
      if (tg.isVersionAtLeast && tg.isVersionAtLeast('7.7')) { try { tg.disableVerticalSwipes(); } catch(e){} }
      if (tg.BackButton) {
        if (opts.back) { tg.BackButton.show(); tg.BackButton.onClick(function(){ if (!opts.onBack || !opts.onBack()) location.href = '/'; }); }
        else tg.BackButton.hide();
      }
    }
    applyScheme();
    matchMedia('(prefers-color-scheme: light)').addEventListener('change', function(){ if (getModePref() === 'auto') applyScheme(); });
    bindThemeToggle();
    if (!opts.onReady) return;
    checkAccess().then(function(ok){
      if (ok) { var app = $('app'); if (app) app.classList.remove('hidden'); opts.onReady(); }
      else showGate(function(){ var app = $('app'); if (app) app.classList.remove('hidden'); opts.onReady(); });
    });
  }

  return { tg: tg, $: $, esc: esc, haptic: haptic, api: api, toast: toast, confirmAsync: confirmAsync, busy: busy,
    fmtWhen: fmtWhen, fmtTime: fmtTime, fmtAgo: fmtAgo, icon: icon, boot: boot, headers: headers };
})();
