/* изменено 2026-12-02 12:49 */
/* изменено 2026-10-25 00:40 */
/* ============================================================
   Вкладка «Аренда» пульта такси: @BY_Taxi_Bot — сколько объявлений в ленте и каких, новые по дням,
   цены аренды, популярные машины, кто ищет водителей, заявки, конвейер (сбор → разбор → мини-апп).
   «На проверке» — объявления из кнопки «Разместить» в мини-аппе: опубликовать / отклонить (автору напишет бот).
   «Посещаемость» — сколько людей открывали бота (сегодня / 7 дней / всего в базе) и один график с переключателем
   «Объявления | Люди» по дням.
   API — GET /api/taxi/arenda (admin/arenda_db.py, только чтение). Вкладки «Чаты | Аренда» — тоже здесь;
   taxi.js про аренду ничего не знает.
   ============================================================ */
(function(){
  var P = Pult, $ = P.$, esc = P.esc;
  P.listingLink = function(no){
    if (!/^[1-9]\d*$/.test(String(no))) return '';
    var url = 'https://t.me/BY_Taxi_Bot?startapp=n' + no;
    return '<a class="ar-listing-no" href="'+url+'" target="_blank" rel="noopener" aria-label="Открыть объявление №'+no+' в BY Taxi">№'+no+'</a>';
  };
  document.addEventListener('click', function(e){
    var a = e.target.closest('a.ar-listing-no');
    if (a && P.tg && P.tg.openTelegramLink){ e.preventDefault(); e.stopPropagation(); P.tg.openTelegramLink(a.href); }
  }, true);
  var TAB_KEY = 'taxi_tab';
  var data = null, loading = false, shownOnce = false;
  var reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;

  var SVG = {
    car: '<path d="M5 16V11l2-5h10l2 5v5"/><path d="M3 16h18v3H3z"/><circle cx="7.5" cy="16" r="1.5"/><circle cx="16.5" cy="16" r="1.5"/>',
    job: '<rect x="3" y="7" width="18" height="13" rx="2"/><path d="M9 7V4h6v3M3 12h18"/>',
    sale: '<path d="M20 12l-8 8-9-9V3h8z"/><circle cx="7.5" cy="7.5" r="1.5"/>',
    drv: '<circle cx="12" cy="8" r="4"/><path d="M4 21c1-4 4-6 8-6s7 2 8 6"/>',
    tg: '<path d="M21 4L3 11l6 2 2 6 3-4 5 4z"/><path d="M9 13l8-6"/>',
    back: '<path d="M15 6l-6 6 6 6"/>',
    src: '<path d="M4 11a9 9 0 019 9M4 4a16 16 0 0116 16"/><circle cx="5" cy="19" r="1.4"/>',
    phone: '<path d="M5 4h4l2 5-2.5 1.5a11 11 0 005 5L15 13l5 2v4a2 2 0 01-2 2A16 16 0 013 6a2 2 0 012-2z"/>'
  };
  function ico(name){ return '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' + SVG[name] + '</svg>'; }
  function plural(n, a, b, c){ var m = n % 10, h = n % 100; return m === 1 && h !== 11 ? a : m >= 2 && m <= 4 && (h < 12 || h > 14) ? b : c; }
  function fmtN(n){ return String(n == null ? '–' : n).replace(/\B(?=(\d{3})+(?!\d))/g, ' '); }

  // ---------- вкладки ----------
  function getTab(){
    if (location.hash === "#marketing") return "marketing";
    if (location.hash === '#admin' || (location.pathname === '/arenda' && /[?&]no=\d+/.test(location.search))) return 'admin';
    if (location.pathname === '/arenda' || location.hash === '#arenda') return 'arenda';   // плитка «Аренда» на хабе
    if (location.hash === '#chats') return 'chats';
    return 'overview';
  }
  function setTab(tab, save){
    $('paneOverview').classList.toggle('hidden', tab !== 'overview');
    $('pultTabs').querySelectorAll('button').forEach(function(b){
      var on = b.dataset.tab === tab; b.classList.toggle('is-on', on); b.setAttribute('aria-selected', on);
    });
    $('paneChats').classList.toggle('hidden', tab !== 'chats');
    $('paneArenda').classList.toggle('hidden', tab !== 'arenda');
    var admin = $('paneArendaAdmin');
    admin.classList.toggle('hidden', tab !== 'admin');
    if (tab === 'admin' && !admin.firstElementChild) ArManage.mount(admin, loadPhoto);
    var marketing = $('paneMarketing');
    marketing.classList.toggle('hidden', tab !== 'marketing');
    if (tab === 'marketing') ArMarketing.show(marketing);
    if (save) {
      try { localStorage.setItem(TAB_KEY, tab); } catch(e){}
      history.replaceState(null, '', { overview:'/taxi', arenda: '/arenda', admin: '/arenda#admin', marketing: '/taxi#marketing', chats: '/taxi#chats' }[tab]);
      window.scrollTo(0,0);
    }
    if (tab === 'arenda') { if (!data) skeleton(); load(); }
    if (tab === 'overview') load();
  }

  // ---------- герой ----------
  function hero(d){
    var p = d.pipeline, ok = p.api_ok === true && p.bot_ok === true, bad=p.api_ok===false || p.bot_ok===false;
    var k = d.kinds, td = d.today || {};
    var kinds = [
      ['car', k.car_rent, plural(k.car_rent, 'машина в аренду', 'машины в аренду', 'машин в аренду'), 'var(--car)', td.car_rent],
      ['job', k.driver_wanted, plural(k.driver_wanted, 'вакансия парков', 'вакансии парков', 'вакансий парков'), 'var(--job)', td.driver_wanted],
      ['sale', k.buyout, 'из аренды — с выкупом', '#C9A8FF', td.buyout],
      ['drv', k.driver_seeking, plural(k.driver_seeking, 'анкета водителя', 'анкеты водителей', 'анкет водителей'), 'var(--drv)', td.driver_seeking]
    ];
    return '<div class="ar-hero">' +
      '<div class="ar-hero-top"><span class="ar-brand">BY TAXI BOT</span>' +
        '<span class="ar-live' + (ok ? '' : bad?' bad':' idle') + '"><i></i>' + (ok ? 'работает' : p.api_ok===false?'мини-апп не отвечает':p.bot_ok===false?'бот остановлен':'не проверено') + '</span></div>' +
      '<div class="ar-big"><span class="ar-num" id="arNum" data-n="' + d.active + '">' + fmtN(shownOnce || reduce ? d.active : 0) + '</span>' +
        '<span class="ar-big-lbl">' + plural(d.active, 'объявление', 'объявления', 'объявлений') + ' в ленте такси</span></div>' +
      '<p class="ar-sub"><b>+' + fmtN(d.fresh.today) + '</b> сегодня · <b>' + fmtN(d.fresh.d7) + '</b> за неделю</p>' +
      '<div class="ar-kinds">' + kinds.map(function(x){
        return '<div class="ar-kind"><span class="ar-kind-ico" style="color:' + x[3] + ';background:color-mix(in srgb, ' + x[3] + ' 16%, transparent)">' + ico(x[0]) + '</span>' +
          '<span style="min-width:0"><div class="ar-kind-n">' + fmtN(x[1]) + ' <span class="ar-kind-td" title="новых за сегодня">(+' + fmtN(x[4] || 0) + ')</span></div><div class="ar-kind-l">' + x[2] + '</div></span></div>';
      }).join('') + '</div>' +
      '<div class="ar-btns"><a class="ar-open" id="arOpen" href="' + esc(d.bot_link) + '" target="_blank" rel="noopener">' + ico('tg') + 'Открыть бота</a>' +
        '<button class="ar-open sec" id="arSrcBtn" type="button">' + ico('src') + 'Источники · ' + (d.sources || []).filter(function(s){ return s.active; }).length + '</button>' +
        '<button class="ar-open sec" id="arCtBtn" type="button">' + ico('phone') + 'Контакты</button>' +
        '<button class="ar-open sec" id="arFindOpen" type="button">Найти по номеру</button>' +
        '<button class="ar-open sec" id="arVerifiedBtn" type="button">Проверенные · ' + (d.verified ? d.verified.items.length : 0) + '</button></div>' +
    '</div>';
  }
  function countUp(){
    var el = $('arNum'); if (!el || shownOnce || reduce) { shownOnce = true; return; }
    shownOnce = true;
    var to = +el.dataset.n, t0 = performance.now(), ms = 900;
    (function step(t){
      var p = Math.min(1, (t - t0) / ms), e = 1 - Math.pow(1 - p, 3);
      el.textContent = fmtN(Math.round(to * e));
      if (p < 1) requestAnimationFrame(step);
    })(t0);
    setTimeout(function(){ el.textContent = fmtN(to); }, ms + 100);   // если кадры не пришли (фоновая вкладка)
  }

  // ---------- новые по дням: столбики стопкой ----------
  function daysChart(d){
    var days = d.days.slice();
    while (days.length > 7 && !(days[0].cars + days[0].jobs + days[0].drivers)) days.shift();   // пустое начало истории не показываем
    var W = 300, H = 128, L = 4, R = 4, T = 14, B = 104, n = days.length;
    var tot = days.map(function(x){ return x.cars + x.jobs + x.drivers; });
    var max = Math.max.apply(null, tot.concat([1]));
    var slot = (W - L - R) / n, bw = Math.min(22, slot * 0.62);
    var y = function(v){ return (B - T) * v / max; };
    var p = ['<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + B + '" y2="' + B + '"/>'];
    days.forEach(function(x, i){
      var cx = L + slot * i + slot / 2, x0 = (cx - bw / 2).toFixed(1), top = B;
      [['bar-car', x.cars], ['bar-job', x.jobs], ['bar-drv', x.drivers]].forEach(function(s){
        if (!s[1]) return;
        var h = Math.max(2, y(s[1])); top -= h;
        p.push('<rect class="' + s[0] + '" x="' + x0 + '" y="' + top.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + (h - 1).toFixed(1) + '" rx="2"/>');
      });
      if (tot[i]) p.push('<text class="bar-val" x="' + cx.toFixed(1) + '" y="' + (top - 4).toFixed(1) + '">' + tot[i] + '</text>');
      var dd = x.day.split('-'), last = i === n - 1;
      if ((n - 1 - i) % 2 === 0) {                                 // через день от сегодня — подписи не слипаются
        p.push('<text class="lbl lbl-x' + (last ? ' lbl-today' : '') + '" x="' + cx.toFixed(1) + '" y="' + (H - 6) + '">' + (last ? 'вчера' : dd[2] + '.' + dd[1]) + '</text>');
      }
    });
    return '<div>' +
      '<div class="chart-head"><span class="chart-title">Новые объявления по дням</span>' +
        '<span><span class="chart-now">' + fmtN(d.fresh.d7) + '</span><span class="chart-delta flat">за 7 дн</span></span></div>' +
      '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Новые объявления по дням за ' + n + ' дней">' + p.join('') + '</svg>' +
      '<div class="ar-legend"><span><i style="background:var(--car)"></i>машины</span><span><i style="background:var(--job)"></i>вакансии</span><span><i style="background:var(--drv)"></i>водители</span></div>' +
      '<div class="ar-note">Только впервые появившиеся, по дню публикации. Сегодняшние — после ночного сбора в 00:10.</div>' +
    '</div>';
  }

  // ---------- цены ----------
  function prices(d){
    var w = d.price.week, dy = d.price.day;
    if (!w.n && !dy.n) return '';
    var labels = ['< 400', '400–<500', '500–<600', '≥ 600'];
    var max = Math.max.apply(null, w.bands.concat([1]));
    var weekly = w.n ? '<div class="ar-price-top"><span class="ar-price">' + fmtN(w.med) +
      '<small> BYN / неделя</small></span></div>' +
      '<p class="ar-stat-note">Медиана по объявлениям с недельной ценой · ' + fmtN(w.n) + ' из ' + fmtN(d.kinds.car_rent) +
      ' в аренде для такси</p><p class="ar-range">У половины объявлений цена от <b>' + w.p25 + '</b> до <b>' + w.p75 + '</b> BYN.</p>' +
      '<div class="ar-bars">' + w.bands.map(function(v, i){
        return '<div class="ar-bar"><span class="ar-bar-l">' + esc(labels[i]) + '</span>' +
          '<span class="ar-bar-track"><span class="ar-bar-fill" style="display:block;width:' + (v / max * 100).toFixed(1) + '%"></span></span>' +
          '<span class="ar-bar-n">' + v + '</span></div>';
      }).join('') + '</div>' : '';
    var daily = dy.n ? '<div class="ar-daily"><strong>' + fmtN(dy.med) +
      ' BYN / сутки</strong><span class="ar-stat-note">Медиана · ' + fmtN(dy.n) + ' ' +
      plural(dy.n, 'объявление', 'объявления', 'объявлений') + '</span></div>' : '';
    return '<h2 class="section-title">Цены аренды</h2><div class="card">' + weekly + daily + '</div>';
  }

  function parkStats(d){
    var c = d.park_counts;
    if (!c) return ranks('Вакансии по паркам', '', d.parks);
    var hint = 'Всего вакансий — ' + c.total + '. С названием — ' + c.named + ', без названия — ' + (c.total - c.named) +
      '. Разных названий — ' + c.orgs + '.';
    if (!d.parks.length) return '<h2 class="section-title">Вакансии по паркам</h2><p class="section-hint">' + hint + '</p>';
    return ranks('Вакансии по паркам', hint, d.parks);
  }

  function ranks(title, hint, items, side){
    if (!items.length) return '';
    var max = items[0].n;
    return '<h2 class="section-title">' + title + '</h2>' + (hint ? '<p class="section-hint">' + hint + '</p>' : '') +
      '<div class="card">' + items.map(function(x, i){
        return '<div class="ar-rank"><span class="ar-pos">' + (i + 1) + '</span>' +
          '<div class="ar-rank-body"><div class="ar-rank-name">' + (x.no ? P.listingLink(x.no)+' ' : '') + esc(x.name) + contactStar(x.confirmed) + '</div>' +
            '<div class="ar-rank-track"><i style="width:' + (x.n / max * 100).toFixed(0) + '%;animation-delay:' + (i * 0.05) + 's"></i></div></div>' +
          '<div class="ar-rank-side"><div class="ar-rank-n">' + x.n + '</div>' + (side ? side(x) : '') + '</div></div>';
      }).join('') + '</div>';
  }

  // ---------- топ избранного (13.10) ----------
  // сворачиваемые блоки «Избранное» и «Реклама» (29.10, владелец: «лента очень длинная») — как «Подписки на новые»
  var boxOpen = { arFav: false, arPromo: false, arCont: true, arContactGroups: false, arOwnerRating: false };
  function box(id, ico, title, sub, inner){
    return '<details class="ar-own-box" id="' + id + '"' + (boxOpen[id] ? ' open' : '') + '><summary>' +
        '<span class="ar-own-box-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">' + ico + '</svg></span>' +
        '<span class="ar-own-box-t">' + title + '<small>' + sub + '</small></span>' +
        '<svg class="ar-own-box-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' +
      '</summary><div class="ar-own-box-body">' + inner + '</div></details>';
  }
  document.addEventListener('toggle', function(e){ if (e.target.id in boxOpen) boxOpen[e.target.id] = e.target.open; }, true);
  var FAV_KEY = 'ar_fav_period', FAV_L = { today: 'Сегодня', week: 'Неделя', all: 'Всё время' };
  function favTop(d){
    var f = d.fav_top; if (!f) return '';
    var cur = 'week'; try { cur = localStorage.getItem(FAV_KEY) || 'week'; } catch(e){}
    if (!f[cur]) cur = 'week';
    var seg = Object.keys(FAV_L).map(function(k){ return '<button type="button" role="tab" data-favp="' + k + '" class="' + (cur === k ? 'is-on' : '') + '" aria-selected="' + (cur === k) + '">' + FAV_L[k] + '</button>'; }).join('');
    var side = function(x){ return x.price ? '<div class="ar-rank-price">' + (x.period === 'percent' ? fmtN(x.price) + '%' : fmtN(x.price) + ' BYN ' + (PER_L[x.period] || '')) + '</div>' : ''; };
    var name = function(x){ return { name: x.name, no: x.no, n: x.n, price: x.price, period: x.period }; };
    var cars = (f[cur].cars || []).map(name), jobs = (f[cur].jobs || []).map(name);
    var body = (ranks('Машины', 'Сколько человек добавили в избранное.', cars, side) + ranks('Вакансии парков', '', jobs, side)) ||
      '<div class="empty">За этот период в избранное ещё никто не добавлял.</div>';
    return box('arFav', '<path d="M20.8 4.6a5.5 5.5 0 0 0-7.8 0L12 5.7l-1-1.1a5.5 5.5 0 0 0-7.8 7.8l1 1.1L12 21l7.8-7.5 1-1.1a5.5 5.5 0 0 0 0-7.8z"/>', 'Топ избранного', 'что чаще добавляют в избранное',
      '<div class="seg" role="tablist" aria-label="Период" style="margin:0 0 8px">' + seg + '</div><div id="arFavBody">' + body + '</div>');
  }

  // ---------- связались с владельцами (01.11; 02.11 владелец: «сделай красиво» — карточка как у избранного, плитки 2×2, топ с полосками) ----------
  var CONT_L = [['call', 'Позвонить'], ['tg', 'Открыть Telegram'], ['copy', 'Скопировать номер'], ['chat', 'Чат']];
  var contactOpen = Object.create(null);
  var contactPeriod = '7', contactKind = 'all', contactVerified = 'all';
  var contactPeriodLabels = {today:'Сегодня', '7':'7 дней', '30':'30 дней'};
  function contactSeg(key, labels, selected){
    return '<div class="ar-ct-seg" role="group" aria-label="'+({period:'Период',kind:'Тип объявления',verified:'Подтверждение'}[key])+'">'+(key==='period'?['today','7','30']:Object.keys(labels)).map(function(k){return '<button type="button" data-contact-'+key+'="'+k+'" aria-pressed="'+(selected===k)+'" class="'+(selected===k?'on':'')+'">'+labels[k]+'</button>';}).join('')+'</div>';
  }
  function contactFiltered(groups){
    return (groups||[]).map(function(g){
      if(contactKind==='all') return g;
      var p=(g.by_kind||{})[contactKind]; if(!p) return null;
      var items=g.items.filter(function(x){return x.kind===contactKind;});
      return Object.assign({},g,p,{items:items,cars:contactKind==='car_rent'?items.length:0,parks:contactKind==='driver_wanted'?items.length:0});
    }).filter(function(g){return g&&(contactVerified==='all'||g.confirmed===(contactVerified==='yes'));}).sort(function(a,b){return b.people-a.people||b.presses-a.presses;});
  }
  function contactDelta(value, previous){
    if(previous==null) return '<span class="ar-ct-delta">Нет истории для сравнения</span>';
    var d=value-previous, change=previous?Math.round(Math.abs(d)/previous*100)+'%':d?'с 0':'0%';
    return '<span class="ar-ct-delta '+(d>0?'up':d<0?'down':'')+'">'+(d>0?'↑ ':d<0?'↓ ':'≈ ')+change+' · было '+fmtN(previous)+'</span>';
  }
  function contactStar(confirmed){return confirmed === true ? '<svg class="ar-contact-check" role="img" aria-label="Контакт подтверждён" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9.5"/><path d="m7.5 12 3 3 6-6"/></svg>' : '';}
  function contactBadge(confirmed){return contactStar(confirmed);}
  function contactGroups(groups){
    if (!Array.isArray(groups)) return '<p class="section-hint">Группировка пока недоступна.</p>';
    var labels = {call:'📞',tg:'✈️',copy:'📋',chat:'💬'};
    function methods(x){return CONT_L.map(function(m){return '<span title="'+m[1]+'">'+labels[m[0]]+' '+fmtN(x.methods[m[0]])+'</span>';}).join(' ');}
    function people(x){return fmtN(x.people)+' '+plural(x.people,'человек','человека','человек')+' · '+fmtN(x.presses)+' '+plural(x.presses,'нажатие','нажатия','нажатий');}
    return box('arContactGroups', '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M16 3.1a4 4 0 0 1 0 7.8M22 21v-2a4 4 0 0 0-3-3.9"/><circle cx="9" cy="7" r="4"/>', 'С кем связывались', fmtN(groups.length) + ' ' + plural(groups.length, 'владелец', 'владельца', 'владельцев'), '<p class="section-hint">Выбранный период · только активные объявления. Один человек считается один раз у каждого владельца. Выше — больше людей.</p>' +
      contactSeg('verified',{all:'Все',yes:'С галочкой',no:'Без галочки'},contactVerified)+'<div class="ar-verified-list">'+(groups.map(function(g){
        return '<details class="ar-verified-owner" data-contactowner="'+esc(g.id)+'"'+(contactOpen[g.id]?' open':'')+'><summary><strong>'+esc(g.name)+contactBadge(g.confirmed)+'<small style="display:block;font-size:15.5px;font-weight:400;color:var(--ink-soft);margin-top:4px">'+people(g)+'</small></strong><span class="ar-verified-counts" style="font-size:14px;gap:6px">🏢 '+g.parks+' 🚘 '+g.cars+'</span><span class="ar-verified-chevron" aria-hidden="true">⌄</span></summary><div class="ar-verified-rows"><div class="section-hint" style="display:flex;flex-wrap:wrap;gap:10px;margin:4px 0">'+methods(g)+'</div>'+g.items.map(function(x){
          var kind=x.kind==='driver_wanted'?'Парк':x.kind==='car_rent'?'Машина':'Анкета';
          return '<article class="ar-verified-card"><div class="ar-verified-info"><span class="ar-new-ph ar-verified-photo"'+(x.photo?' data-ph="l'+x.no+'"':'')+' aria-hidden="true">'+ico(x.kind==='driver_wanted'?'job':x.kind==='car_rent'?'car':'drv')+'</span><div class="ar-verified-text"><strong>'+esc(x.title)+contactBadge(x.confirmed)+'</strong><span>'+P.listingLink(x.no)+' · '+kind+(x.city?' · '+esc(x.city):'')+'</span><b>'+people(x)+'</b><span style="display:flex;flex-wrap:wrap;gap:8px">'+methods(x)+'</span></div></div></article>';
        }).join('')+'</div></details>';
      }).join('') || '<div class="empty">Нет владельцев по выбранному фильтру.</div>')+'</div>');
  }
  function contactCharts(c){
    var days = Array.isArray(c.days) ? c.days : [];
    var max = days.reduce(function(a,x){return Math.max(a,x.presses,x.people);},1);
    function bar(n,cl){return '<i class="'+cl+'" style="height:'+(n/max*100).toFixed(2)+'%"></i>';}
    function date(s){return s.slice(8)+'.'+s.slice(5,7);}
    var daily = days.length ? '<div class="ar-ct-legend"><span><i class="ar-ct-person"></i>Люди</span><span><i class="ar-ct-press"></i>Нажатия</span></div><div class="ar-ct-days">'+days.map(function(x){
      var label=x.label||date(x.day);
      return '<div class="ar-ct-day" aria-label="'+label+': людей '+x.people+', нажатий '+x.presses+'"><div class="ar-ct-bars" aria-hidden="true">'+bar(x.people,'ar-ct-person')+bar(x.presses,'ar-ct-press')+'</div><time datetime="'+esc(x.day)+'">'+label+'</time><span class="ar-ct-person-n">'+fmtN(x.people)+'</span><span class="ar-ct-press-n">'+fmtN(x.presses)+'</span></div>';
    }).join('')+'</div><p class="section-hint">По Минску. Крайние интервалы могут быть неполными. Люди уникальны внутри каждого интервала.'+(contactPeriod==='30'?' Прокрути график вправо.':'')+'</p>' : '<p class="section-hint">Динамика пока недоступна.</p>';
    var methods = CONT_L.map(function(x){return {name:x[1],n:((c.d7||{})[x[0]]||0)};});
    var colors=['#22B981','#2AABEE','#F5B301','#A78BFA'];
    var total=methods.reduce(function(a,x){return a+x.n;},0), start=0;
    var stops=methods.map(function(x,i){var end=start+(total?x.n/total*100:0),s=colors[i]+' '+start+'% '+end+'%';start=end;return s;});
    var ring='<div class="ar-ct-ring" style="'+(total?'background:conic-gradient('+stops.join(',')+')':'')+'"><b>'+fmtN(total)+'<small>нажатий</small></b></div>';
    var breakdown='<div class="ar-ct-methods">'+methods.map(function(x,i){return '<div><i style="background:'+colors[i]+'"></i><span>'+esc(x.name)+'</span><strong>'+fmtN(x.n)+' · '+(total?(x.n/total*100).toFixed(1).replace('.',','):'0')+'%</strong></div>';}).join('')+'</div>';
    return '<div class="ar-ct-chart"><h3>Динамика '+(contactPeriod==='today'?'по 3 часа':'по дням')+'</h3>'+daily+'</div><div class="ar-ct-chart"><h3>Способы связи</h3><div class="ar-ct-breakdown">'+ring+breakdown+'</div></div>';
  }
  function contactAnalytics(p){
    var prev=p.previous, groups=p.owner_groups||[], filtered=contactFiltered(groups);
    var yes=groups.filter(function(g){return g.confirmed;}), known=groups.reduce(function(a,g){return a+g.presses;},0), confirmed= yes.reduce(function(a,g){return a+g.presses;},0);
    var percent=function(n,d){return d?Math.round(n/d*100)+'%':'—';};
    var priority=groups.filter(function(g){return !g.confirmed&&g.people>0;}).slice(0,5);
    var top=filtered.filter(function(g){return g.people>0;}).slice(0,10);
    var rank=function(title,hint,rows){return rows.length?ranks(title,hint,rows.map(function(g){return {name:g.name,n:g.people,confirmed:g.confirmed};})):'<h3>'+title+'</h3><p class="section-hint">Нет данных за период.</p>';};
    var tiles=CONT_L.map(function(x){return '<div class="stat-tile"><div class="stat-value">'+fmtN(p.counts[x[0]]||0)+'</div><div class="stat-label">'+x[1]+'</div>'+contactDelta(p.counts[x[0]]||0,prev?prev.counts[x[0]]||0:null)+'</div>';}).join('');
    return contactSeg('period',contactPeriodLabels,contactPeriod)+
      '<p class="section-hint">'+(contactPeriod==='today'?'Сравнение со вчерашним днём до этого же времени.':'Сравнение с предыдущим таким же периодом.')+(!p.people_complete?' Люди учитываются с '+esc(p.first_identified||'начала записи')+'.':'')+'</p>'+
      '<div class="stat-grid ar-cont-grid"><div class="stat-tile"><div class="stat-value">'+fmtN(p.people)+'</div><div class="stat-label">Людей</div>'+contactDelta(p.people,prev?prev.people:null)+'</div><div class="stat-tile"><div class="stat-value">'+fmtN(p.presses)+'</div><div class="stat-label">Нажатий</div>'+contactDelta(p.presses,prev?prev.presses:null)+'</div>'+tiles+'</div>'+
      '<div class="ar-ct-chart"><h3>Конверсия открытий контактов</h3><div class="ar-ct-funnel"><div><span>Открыли контакты</span><b>'+fmtN(p.opened)+'</b></div><div><span>Затем выбрали связь</span><b>'+fmtN(p.converted)+'</b></div><div><span>Конверсия</span><b>'+percent(p.converted,p.opened)+'</b></div><div><span>Всего открытий</span><b>'+fmtN(p.counts.open||0)+'</b></div></div><p class="section-hint">Уникальные люди, выбравшие связь после открытия контакта того же объявления. Не включает прямые нажатия без открытия. Не означает состоявшийся разговор.</p></div>'+
      contactCharts({days:p.days,d7:p.counts})+
      '<div class="ar-ct-chart"><h3>Подтверждение владельцев</h3><div class="ar-ct-share" aria-hidden="true"><i style="width:'+(known?confirmed/known*100:0)+'%"></i></div><div class="ar-ct-funnel"><div><span>С галочкой · '+yes.length+' владельцев</span><b>'+percent(confirmed,known)+'</b></div><div><span>Без галочки · '+(groups.length-yes.length)+' владельцев</span><b>'+percent(known-confirmed,known)+'</b></div></div><p class="section-hint">Доля нажатий по активным объявлениям, статус подтверждения на сегодня.</p></div>'+
      '<h3>Рейтинг владельцев</h3>'+contactSeg('kind',{all:'Все',car_rent:'Машины',driver_wanted:'Парки'},contactKind)+
      rank('Топ-10','По уникальным людям · с выбранными фильтрами.',top)+
      rank('Приоритет на подтверждение','Топ-5 без галочки по числу заинтересованных людей · все категории.',priority)+contactGroups(filtered);
  }
  function contacts(d){
    var c = d.contact_ev; if (!c || c.available === false) return '<h2 class="section-title">Связь с владельцами</h2><p class="section-hint">Данные о нажатиях недоступны.</p>';
    var n = function(o, k){ return (o && o[k]) || 0; };
    var sum = function(o){ return CONT_L.reduce(function(a, x){ return a + n(o, x[0]); }, 0); };
    var p=c.periods&&c.periods[contactPeriod];
    var tiles = CONT_L.map(function(x){
      return '<div class="stat-tile"><div class="stat-value">' + fmtN(n(c.d7, x[0])) + '</div><div class="stat-label">' + x[1] + '</div><div class="ar-stat-note">Сегодня · ' + fmtN(n(c.today, x[0])) + '</div></div>';
    }).join('');
    return box('arCont', '<path d="M22 16.9v3a2 2 0 0 1-2.2 2 19.8 19.8 0 0 1-8.6-3.1 19.5 19.5 0 0 1-6-6A19.8 19.8 0 0 1 2.1 4.2 2 2 0 0 1 4.1 2h3a2 2 0 0 1 2 1.7c.1.9.4 1.8.7 2.7a2 2 0 0 1-.5 2.1L8 9.8a16 16 0 0 0 6 6l1.3-1.3a2 2 0 0 1 2.1-.4c.9.3 1.8.6 2.7.7a2 2 0 0 1 1.7 2z"/>',
      'Связь с владельцами', (p?contactPeriodLabels[contactPeriod]:'За 7 дней')+': ' + fmtN(p?p.people:c.people) + ' ' + plural(p?p.people:c.people, 'человек', 'человека', 'человек') + ' · нажатий: ' + fmtN(p?p.presses:sum(c.d7)),
      p?contactAnalytics(p):'<div class="stat-grid ar-cont-grid">' + tiles + '</div>' +
      '<p class="section-hint" style="margin:6px 0 0">Открытий карточки контакта за 7 дней — ' + fmtN(n(c.d7, 'open')) + '. Сегодняшние нажатия входят в итог.</p>' +
      contactCharts(c) + contactGroups(Array.isArray(c.owner_groups)?contactFiltered(c.owner_groups):c.owner_groups));
  }

  // ---------- реклама в ленте (29.10): сколько показов и нажатий у «Вождя» и у «здесь может быть ваша реклама» ----------
  var PROMO_L = { vozhd: 'Парк «Вождь»', slot: 'Свободное место («ваша реклама»)', popup: 'Всплывающее окно «Вождь»', bankpop: 'Всплывающее окно банка (75 BYN)' };
  function promoStats(d){
    var p = d.promo; if (!p) return '';
    var per = [['today', 'сегодня'], ['week', '7 дней'], ['all', 'всё время']];
    var bsum = function(per, f){ return (p[per].boost || []).reduce(function(a, b){ return a + b[f]; }, 0); };
    var all = Object.keys(PROMO_L).reduce(function(a, k){ return a + p.all[k].clicks; }, 0) + bsum('all', 'clicks');
    return box('arPromo', '<path d="M3 11v2a1 1 0 0 0 1 1h2l5 4V6L6 10H4a1 1 0 0 0-1 1z"/><path d="M15.5 8.5a5 5 0 0 1 0 7"/>', 'Реклама в ленте', 'Нажатия на рекламу за всё время · ' + fmtN(all),
      Object.keys(PROMO_L).map(function(k){
      var tiles = per.map(function(x){
        var r = p[x[0]][k], ctr = r.views ? Math.round(r.clicks / r.views * 100) : 0;
        return '<div class="stat-tile"><div class="stat-value">' + fmtN(r.clicks) + '</div><div class="stat-label">нажали · ' + x[1] + '<br>' + fmtN(r.views) + ' показов (' + fmtN(r.vu) + ' чел.), ' + ctr + '%' + (k === 'popup' ? '<br>условия открыли: ' + fmtN(r.more) : '') + '</div></div>';
      }).join('');
      return '<div style="margin:0 0 6px;font-weight:600">' + esc(PROMO_L[k]) + '</div><div class="stat-grid" style="margin-bottom:12px">' + tiles + '</div>';
    }).join('') + bankStats(p, per) + boostStats(p, per, bsum) + serviceClicks(p.all));
  }

  function serviceClicks(all){
    if (!all.fhint || !all.owner) return '';
    return '<h3>Подсказки приложения</h3><p class="ar-stat-note">Отдельно от рекламы · нажатия за всё время</p>' +
      '<div class="ar-daily"><span>Подсказка фильтра</span><strong>' + fmtN(all.fhint.clicks) + '</strong></div>' +
      '<div class="ar-daily"><span>«Нашли своё объявление?»</span><strong>' + fmtN(all.owner.clicks) + '</strong></div>';
  }

  // 16.11 (владелец): страница Банка БелВЭБ — сколько человек зашли
  function bankStats(p, per){
    if (!p.all.bank) return '';
    var tiles = per.map(function(x){
      var b = p[x[0]].bank || {};
      return '<div class="stat-tile"><div class="stat-value">' + fmtN(b.ou || 0) + '</div><div class="stat-label">чел. зашли · ' + x[1] + '<br>' +
        fmtN(b.opens || 0) + ' заходов, «Оставить заявку» — ' + fmtN(b.fu || 0) + ' чел., анкет ' + fmtN(b.leads || 0) + '</div></div>';
    }).join('');
    return '<div style="margin:0 0 6px;font-weight:600">Страница Банка БелВЭБ</div><div class="stat-grid" style="margin-bottom:12px">' + tiles + '</div>';
  }

  // «Партнёр сервиса» (05.11): итог по всем выделенным карточкам + каждая карточка за всё время
  function boostStats(p, per, bsum){
    if (!(p.all.boost || []).length) return '';
    var tiles = per.map(function(x){
      var v = bsum(x[0], 'views'), c = bsum(x[0], 'clicks'), ctr = v ? Math.round(c / v * 100) : 0;
      return '<div class="stat-tile"><div class="stat-value">' + fmtN(c) + '</div><div class="stat-label">нажали «Контакт» · ' + x[1] + '<br>' + fmtN(v) + ' показов, ' + ctr + '%</div></div>';
    }).join('');
    var rows = p.all.boost.map(function(b){
      return '<div style="margin:0 0 8px;line-height:1.4">' + P.listingLink(b.no) + ' ' + esc(b.title) + '<br><span class="section-hint" style="margin:0">' +
        fmtN(b.views) + ' показов (' + fmtN(b.vu) + ' чел.) · нажали ' + fmtN(b.clicks) + ' (' + fmtN(b.cu) + ' чел.)</span></div>';
    }).join('');
    var until = p.all.boost[0].until || '';   // по последний день включительно
    return '<div style="margin:0 0 6px;font-weight:600">Партнёр сервиса' + (until ? ' · по ' + until : '') + '</div>' +
      '<div class="stat-grid" style="margin-bottom:10px">' + tiles + '</div>' + rows;
  }

  // ---------- подписки на новые (17.10, владелец: «видеть, на что люди подписываются», вместо строки в Спичках) ----------
  var subsOpen = false;
  function subs(d){
    var s = d.subs; if (!s || !s.items || !s.items.length) return '';
    var sub = s.n + ' ' + plural(s.n, 'подписка', 'подписки', 'подписок') + ' · сегодня ' + s.today + ' ' + plural(s.today, 'сообщение', 'сообщения', 'сообщений');
    var rows = s.items.map(function(x){
      var who = x.who || (x.username ? '' : 'id ' + x.tg_id);
      return '<div class="ar-sub' + (x.active ? '' : ' off') + '"><div class="ar-sub-top"><span class="ar-sub-who">' + esc(who) +
          (x.username ? ' <span class="ar-sub-un">@' + esc(x.username) + '</span>' : '') + '</span><span class="ar-sub-kind">' + esc(x.kind) + '</span></div>' +
        '<div class="ar-sub-what">' + esc(x.what) + '</div>' +
        '<div class="ar-sub-meta">' + (x.active ? 'с ' + esc(P.fmtWhen(x.at)) : 'выключена' + (x.off_why ? ' (' + esc(x.off_why) + ')' : '')) +
          ' · сегодня ' + x.today + ', всего ' + x.sent + '</div></div>';
    }).join('');
    return '<details class="ar-own-box" id="arSubs"' + (subsOpen ? ' open' : '') + '><summary>' +
        '<span class="ar-own-box-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M6 8a6 6 0 0 1 12 0c0 7 3 9 3 9H3s3-2 3-9"/><path d="M10.3 21a1.94 1.94 0 0 0 3.4 0"/></svg></span>' +
        '<span class="ar-own-box-t">Подписки на новые<small>' + esc(sub) + '</small></span>' +
        '<svg class="ar-own-box-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' +
      '</summary><div class="ar-own-box-body">' + rows + '</div></details>';
  }
  document.addEventListener('toggle', function(e){ if (e.target.id === 'arSubs') subsOpen = e.target.open; }, true);

  // ---------- реакции 👍/👎 владельцам (24.10, владелец: «таблица по лайкам») ----------
  var rxOpen = false;
  function rxOwner(o){
    if (/^\+?\d{9,}$/.test(o)) return P.fmtPhone ? P.fmtPhone(o) : o;
    if (o.charAt(0) === '@') return o;
    return 'без контакта';
  }
  function reactions(d){
    var r = d.reactions; if (!r || !r.owners || !r.owners.length) return '';
    var no = r.owners.length;
    var sub = no + ' ' + plural(no, 'владелец', 'владельца', 'владельцев') + ' · 👍 ' + r.up + ' · 👎 ' + r.down + ' · ' +
      r.people + ' ' + plural(r.people, 'человек', 'человека', 'человек');
    var rows = r.owners.map(function(o){
      var link = o.no ? 'https://t.me/BY_Taxi_Bot?startapp=n' + o.no : '';
      var bad = o.down > o.up;
      var votes = o.votes.map(function(v){
        var who = v.who || (v.un ? '' : 'id ' + v.id);
        return '<div class="ar-rx-vote"><span class="ar-rx-v' + (v.v > 0 ? ' up' : ' down') + '">' + (v.v > 0 ? '👍' : '👎') + '</span>' +
          '<span class="ar-rx-vwho">' + esc(who) + (v.un ? ' <span class="ar-sub-un">@' + esc(v.un) + '</span>' : '') +
            (v.why ? '<span class="ar-rx-why">' + esc(v.why) + '</span>' : '') + '</span>' +
          '<span class="ar-rx-vmeta">' + [v.no ? P.listingLink(v.no) : '', v.at ? esc(P.fmtWhen(v.at)) : ''].filter(Boolean).join(' · ') + '</span></div>';
      }).join('');
      return '<div class="ar-sub ar-rx' + (bad ? ' bad' : '') + '"><div class="ar-sub-top">' +
          '<span class="ar-sub-who">' + (link ? '<a href="' + link + '" data-tg="' + link + '" target="_blank" rel="noopener">' : '') +
            esc(o.name || rxOwner(o.owner)) + (link ? '</a>' : '') + '</span>' +
          '<span class="ar-rx-n"><span class="up' + (o.up > o.down ? ' lead' : '') + '">👍 ' + o.up + '</span>' +
            '<span class="down' + (bad ? ' lead' : '') + '">👎 ' + o.down + '</span></span></div>' +
        '<div class="ar-sub-meta">' + esc(rxOwner(o.owner)) + ' · в ленте ' + o.live + ' ' + plural(o.live, 'объявление', 'объявления', 'объявлений') + '</div>' +
        '<div class="ar-rx-votes">' + votes + '</div></div>';
    }).join('');
    return '<details class="ar-own-box" id="arRx"' + (rxOpen ? ' open' : '') + '><summary>' +
        '<span class="ar-own-box-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M7 10v12"/><path d="M15 5.88 14 10h5.83a2 2 0 0 1 1.92 2.56l-2.33 8A2 2 0 0 1 17.5 22H4a2 2 0 0 1-2-2v-8a2 2 0 0 1 2-2h2.76a2 2 0 0 0 1.79-1.11L12 2a3.13 3.13 0 0 1 3 3.88Z"/></svg></span>' +
        '<span class="ar-own-box-t">Реакции на объявления<small>' + esc(sub) + '</small></span>' +
        '<svg class="ar-own-box-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' +
      '</summary><div class="ar-own-box-body">' + rows + '</div></details>';
  }
  document.addEventListener('toggle', function(e){ if (e.target.id === 'arRx') rxOpen = e.target.open; }, true);

  // ---------- проверенные карточки (01.12) ----------
  var verifiedFilter = 'all', verifiedOpen = Object.create(null);
  var ratingFilter = 'all', ratingOpen = Object.create(null), ratingPending = false;
  function ownerListingCard(x){
    var price = x.kind === 'driver_wanted' ? [x.fee != null ? fmtN(x.fee)+'% комиссия' : '', x.share != null ? fmtN(x.share)+(x.share_plus?'+':'')+'% водителю' : ''].filter(Boolean).join(' · ') : (x.ask ? 'Цена по запросу' : x.price == null ? '' : fmtN(x.price)+' BYN '+(PER_L[x.period]||''));
    var kind = x.kind === 'driver_wanted' ? 'Парк' : (x.personal ? 'Для себя и доставки' : 'Под такси');
    return '<article class="ar-verified-card"><div class="ar-verified-info"><span class="ar-new-ph ar-verified-photo"'+(x.photo?' data-ph="l'+x.no+'"':'')+' aria-hidden="true">'+ico(x.kind==='driver_wanted'?'job':'car')+'</span><div class="ar-verified-text"><strong>'+esc(x.title)+contactStar(x.confirmed)+'</strong><span>'+P.listingLink(x.no)+' · '+esc(kind)+(x.city?' · '+esc(x.city):'')+'</span><b>'+esc(price||'Условия по звонку')+'</b></div></div></article>';
  }
  function ratingStats(groups){
    return groups.reduce(function(s,g){s.owners++; s.cars+=g.cars; if(g.confirmed===true){s.checked++; s.checkedCars+=g.cars;} return s;},{owners:0,cars:0,checked:0,checkedCars:0});
  }
  function ratingGroups(groups,filter,pending){
    function count(g){return filter==='car_rent'?g.cars:filter==='driver_wanted'?g.parks:g.cars+g.parks;}
    return groups.filter(function(g){return count(g)>0&&(!pending||g.confirmed!==true);}).sort(function(a,b){return (pending?(b.cars-a.cars||b.parks-a.parks):count(b)-count(a))||a.name.localeCompare(b.name,'ru');});
  }
  function ratingPriority(n){return n>=10?['high','Высокий']:n>=5?['medium','Средний']:n>=2?['normal','Обычный']:n===1?['low','Низкий']:['low','Только парки'];}
  function ratingCoverage(title,checked,total,primary){
    var pct=total?Math.round(1000*checked/total)/10:0;
    function percent(x){return total?String(Math.round(x*10)/10).replace('.',',')+'%':'—';}
    return '<div class="ar-rating-coverage'+(primary?' primary':'')+'"><div class="ar-rating-head"><strong>'+title+'</strong><b>'+percent(pct)+'</b></div><div class="ar-ct-share ar-rating-share'+(!total?' empty-share':'')+'" aria-hidden="true"><i style="width:'+ (total?100*checked/total:0)+'%"></i></div><div class="ar-rating-legend"><span><i></i>С галочкой: <b>'+fmtN(checked)+'</b></span><span><i></i>Без галочки: <b>'+fmtN(total-checked)+'</b></span></div></div>';
  }
  function ownerRating(d){
    var v=d.owner_rating; if(!v) return '';
    var all=v.groups||[], stats=ratingStats(all), groups=ratingGroups(all,ratingFilter,ratingPending);
    var filters=[['all','Все'],['car_rent','Машины'],['driver_wanted','Парки']];
    var inner='<div class="ar-rating-overview"><p class="section-hint">Охват всей активной ленты, не число нажатий.</p>'+ratingCoverage('Машины владельцев',stats.checkedCars,stats.cars,true)+ratingCoverage('Владельцы',stats.checked,stats.owners,false)+'</div><button type="button" id="arRatingPending" class="ar-rating-pending'+(ratingPending?' selected':'')+'" aria-pressed="'+ratingPending+'">Кого подтвердить <b>'+fmtN(stats.owners-stats.checked)+'</b></button><p class="section-hint">'+(ratingPending?'Сначала владельцы с наибольшим количеством машин.':'Активные уникальные объявления по владельцам, по убыванию.')+'</p><div class="seg ar-verified-filters" role="group" aria-label="Виды объявлений">'+filters.map(function(f){return '<button type="button" data-ratingfilter="'+f[0]+'" class="'+(ratingFilter===f[0]?'is-on':'')+'" aria-pressed="'+(ratingFilter===f[0])+'">'+f[1]+'</button>';}).join('')+'</div><div class="ar-verified-list">'+(groups.map(function(g,i){
      var rows=g.items.filter(function(x){return ratingFilter==='all'||x.kind===ratingFilter;});
      var p=ratingPriority(g.cars), badge=g.confirmed===true?'':'<span class="ar-rating-priority '+p[0]+'"><i></i>'+p[1]+'</span>';
      return '<details class="ar-verified-owner ar-rating-owner" data-ratingowner="'+esc(g.id)+'"'+(ratingOpen[g.id]?' open':'')+'><summary><span class="ar-rating-position">'+(i+1)+'</span><strong>'+esc(g.name)+contactStar(g.confirmed)+badge+'</strong><span class="ar-rating-counts"><span>'+ico('car')+' '+g.cars+'<span class="ar-rating-sr"> машин</span></span><span>'+ico('job')+' '+g.parks+'<span class="ar-rating-sr"> парков</span></span></span><span class="ar-verified-chevron" aria-hidden="true">⌄</span></summary><div class="ar-verified-rows">'+rows.map(ownerListingCard).join('')+'</div></details>';
    }).join('')||'<div class="empty">'+(ratingPending?'Нет владельцев без галочки в этой категории.':'Нет активных объявлений.')+'</div>')+'</div>';
    return box('arOwnerRating','<path d="M4 20h16M6 17V9h3v8m3 0V4h3v13m3 0v-5h2v5"/>','Рейтинг владельцев',fmtN(v.owners)+' владельцев · '+fmtN(v.cars)+' машин · '+fmtN(v.parks)+' парков',inner);
  }
  function verifiedScreen(d){
    var v = d.verified || {items:[], cars:0, parks:0, owners:0, with_photo:0};
    var filters = [['all','Все',v.items.length], ['car_rent','Машины',v.cars], ['driver_wanted','Парки',v.parks]];
    var groups = (v.groups || []).filter(function(g){return verifiedFilter === 'all' || (verifiedFilter === 'car_rent' ? g.cars : g.parks);});
    return '<button class="ar-back" type="button" id="arVerifiedBack">' + ico('back') + 'Назад</button>' +
      '<h2 class="section-title">Проверенные</h2><p class="section-hint">Активные объявления с зелёной отметкой в BY Taxi.</p>' +
      '<div class="ar-verified-stats">' + [[v.cars,'машин'],[v.parks,'парков'],[v.owners,'владельцев']].map(function(x){return '<div class="stat-tile"><div class="stat-value">'+fmtN(x[0])+'</div><div class="stat-label">'+x[1]+'</div></div>';}).join('') + '</div>' +
      '<p class="section-hint">С фото: ' + fmtN(v.with_photo) + ' из ' + fmtN(v.items.length) + '</p>' +
      '<div class="seg ar-verified-filters" aria-label="Виды объявлений">' + filters.map(function(x){var on=verifiedFilter===x[0];return '<button type="button" data-verfilter="'+x[0]+'" class="'+(on?'is-on':'')+'" aria-pressed="'+on+'">'+x[1]+' '+x[2]+'</button>';}).join('') + '</div>' +
      '<div class="ar-verified-list">' + (groups.map(function(g){
        var rows = g.items.filter(function(x){return verifiedFilter === 'all' || x.kind === verifiedFilter;});
        return '<details class="ar-verified-owner" data-verowner="'+esc(g.id)+'"'+(verifiedOpen[g.id]?' open':'')+'><summary><strong>'+esc(g.name)+contactStar(g.confirmed)+'</strong><span class="ar-verified-counts"><span aria-label="Парков '+g.parks+'">🏢 '+g.parks+'</span><span aria-label="Машин '+g.cars+'">🚘 '+g.cars+'</span></span><span class="ar-verified-chevron" aria-hidden="true">⌄</span></summary><div class="ar-verified-rows">'+rows.map(ownerListingCard).join('')+'</div></details>';
      }).join('') || '<div class="empty">Нет активных объявлений в этом разделе.</div>') + '</div>';
  }

  // ---------- заявки ----------
  // 14.11: свёрнутая плашка; «N новых» — пришло после того, как владелец раскрыл её в прошлый раз (помнит это устройство)
  var LEADS_SEEN = 'ar_leads_seen', leadsOpen = false, leadsMark = null;
  function leadsSeen(){ try { return localStorage.getItem(LEADS_SEEN); } catch(e){ return null; } }
  function leads(d){
    var L = d.leads, seen = leadsSeen();
    var last = L.items.length ? L.items[0].at : null;
    if (seen === null && last) { try { localStorage.setItem(LEADS_SEEN, last); } catch(e){} seen = last; }   // первый запуск — старое не новое
    if (leadsOpen && last) { try { localStorage.setItem(LEADS_SEEN, last); } catch(e){} }                    // открыта — всё видно
    if (leadsMark === null) leadsMark = seen || '';                                                            // что подсвечивать, пока раскрыта
    var isNew = function(x){ return leadsMark && x.at > leadsMark; };
    var nNew = leadsOpen ? 0 : L.items.filter(function(x){ return seen && x.at > seen; }).length;
    var sub = L.total ? 'всего ' + L.total + (last ? ' · последняя ' + P.fmtWhen(last) : '') + (L.n7 ? ' · ' + L.n7 + ' за 7 дн' : '') : 'заявок нет';
    var badge = nNew ? ' <span class="ar-lead-kind held">' + nNew + ' ' + (nNew === 1 ? 'новая' : nNew < 5 ? 'новые' : 'новых') + '</span>' : '';
    var rows = !L.items.length ? '<div class="empty">Заявок нет. Новые появятся здесь и придут в Спички.</div>' : L.items.map(function(x){
      var seek = x.kind === 'seeking', ins = x.kind === 'insurer', biz = x.kind === 'biz', bank = x.kind === 'bank';
      var kind = bank ? 'банк' : biz ? 'бизнес' : ins ? 'страховая' : seek ? (x.want === 'job' ? 'ищет работу' : 'ищет машину') : 'заявка';
      var tel = String(x.phone || '').replace(/[^\d+]/g, '');
      return '<div class="qcard"><div class="qtop"><span class="qtime">' + esc(P.fmtWhen(x.at)) + '</span>' +
        (isNew(x) ? '<span class="ar-lead-kind held">новая</span>' : '') +
        '<div class="qtitle">' + esc(x.name || 'Без имени') + (x.username ? ' <span style="color:var(--ink-soft);font-weight:500">@' + esc(x.username) + '</span>' : '') + '</div>' +
        '<span class="ar-lead-kind' + (seek ? ' seek' : '') + '">' + kind + '</span></div>' +
        (x.title ? '<div class="ar-lead-for">на объявление: ' + esc(x.title) + '</div>' : '') +
        (x.message ? '<div class="ar-lead-msg">' + (ins ? 'Компания: ' : '') + esc(x.message) + '</div>' : '') +
        (tel ? '<div class="qactions"><a class="qbtn ok ar-call" href="tel:' + esc(tel) + '">' + ico('phone') + esc(x.phone) + '</a></div>' : '') +
      '</div>';
    }).join('');
    return '<details class="ar-own-box" id="arLeads" data-last="' + esc(last || '') + '"' + (leadsOpen ? ' open' : '') + '><summary>' +
        '<span class="ar-own-box-ico" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M16 4h2a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2h2"/><rect x="8" y="2" width="8" height="4" rx="1"/><path d="M9 12h6M9 16h4"/></svg></span>' +
        '<span class="ar-own-box-t">Заявки и анкеты' + badge + '<small>' + esc(sub) + '</small></span>' +
        '<svg class="ar-own-box-chev" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 9l6 6 6-6"/></svg>' +
      '</summary><div class="ar-own-box-body">' + rows + '</div></details>';
  }
  document.addEventListener('toggle', function(e){
    if (e.target.id !== 'arLeads') return;
    leadsOpen = e.target.open;
    var b = e.target.querySelector('summary .ar-lead-kind');
    if (leadsOpen) {                       // раскрыл — запомнить самую свежую, метку в заголовке убрать
      var t = e.target.getAttribute('data-last'); if (t) { try { localStorage.setItem(LEADS_SEEN, t); } catch(err){} }
      if (b) b.remove();
    } else { leadsMark = leadsSeen() || ''; e.target.querySelectorAll('.qtop .ar-lead-kind.held').forEach(function(x){ x.remove(); }); }
  }, true);

  // ---------- на проверке (объявления из «Разместить») ----------
  var KIND_L = { car_rent: 'аренда машины', car_sale: 'продажа машины', driver_wanted: 'вакансия парка', driver_seeking: 'анкета водителя', partner: 'скидка для такси' };
  var CAT_L = { acc: 'Бухгалтерия', sto: 'СТО', wash: 'Мойка', tire: 'Шиномонтаж', tow: 'Эвакуатор', cafe: 'Кафе' };
  var PER_L = { week: '/ нед', day: '/ сутки', month: '/ мес', once: '' };
  var photoCache = {};                     // «id/n» → blob-url: фото грузим с доступом пульта, один раз
  function moderation(d){
    var list = d.moderation || [], pend = list.filter(function(x){ return x.status === 'pending'; }), done = list.filter(function(x){ return x.status !== 'pending'; });
    if (!list.length) return '';
    var cards = pend.map(function(x){
      var tel = String(x.phone || '').replace(/[^\d+]/g, ''), ph = [];
      for (var i = 0; i < x.photos; i++) ph.push('<span class="ar-mod-ph" data-ph="' + x.id + '/' + i + '"></span>');
      return '<div class="qcard ar-mod"><div class="qtop"><span class="qtime">' + esc(P.fmtWhen(x.at)) + '</span>' +
          '<div class="qtitle">' + esc(x.title) + '</div><span class="ar-lead-kind' + (x.kind === 'driver_seeking' ? ' seek' : '') + '">' + KIND_L[x.kind] + '</span></div>' +
        (ph.length ? '<div class="ar-mod-phs">' + ph.join('') + '</div>' : '') +
        (x.price ? '<div class="ar-mod-price">' + (x.period === 'percent' ? fmtN(x.price) + '% от кассы' : fmtN(x.price) + ' BYN ' + (PER_L[x.period] || '')) +
          (x.kind === 'driver_seeking' ? ' · бюджет' : '') + '</div>' : '') +
        (x.fee || x.share ? '<div class="ar-mod-price">' + [x.fee ? 'своя машина — комиссия ' + x.fee + '%' : '', x.share ? 'машина парка — водителю ' + x.share + '%' : ''].filter(Boolean).join(' · ') + '</div>' : '') +
        (x.buyout ? '<div class="ar-mod-price">С выкупом: ' + esc(x.buyout_months) + ' мес · взнос ' + (x.down ? fmtN(x.down) + ' BYN' : '0') + '</div>' : '') +
        (x.kind !== 'partner' && (x.services.length || (x.tariffs || []).length || x.features.length) ? '<div class="ar-lead-for">' + esc(x.services.concat(x.tariffs || [], x.features).join(' · ')) + '</div>' : '') +
        (x.kind === 'partner' ? '<div class="ar-mod-price">' + esc(CAT_L[x.category] || '') + ' · −' + esc(x.discount) + '%</div>' +
          '<div class="ar-lead-for">' + [x.address, x.hours].filter(Boolean).map(esc).join(' · ') + '</div>' +
          (x.features.length ? '<div class="ar-lead-for">' + esc(x.features.join(', ')) + '</div>' : '') : '') +
        (x.summary ? '<div class="ar-lead-msg">' + esc(x.summary) + '</div>' : '') +
        '<div class="ar-lead-for">' + esc(x.name || '') + ' · ' + esc(x.phone || '') + (x.username ? ' · @' + esc(x.username) : '') + (x.city ? ' · ' + esc(x.city) : '') + '</div>' +
        '<div class="qactions">' +
          '<button class="qbtn ok" type="button" data-mod="publish" data-id="' + x.id + '">Опубликовать</button>' +
          '<button class="qbtn danger" type="button" data-mod="reject" data-id="' + x.id + '">Отклонить</button>' +
          (tel ? '<a class="qbtn ar-call" href="tel:' + esc(tel) + '" aria-label="Позвонить автору">' + ico('phone') + '</a>' : '') +
        '</div></div>';
    }).join('');
    var recent = done.map(function(x){
      var pub = x.status === 'published';
      return '<div class="ch-row ar-src"><span class="ar-dot ' + (pub ? '' : 'idle') + '" aria-hidden="true"></span>' +
        '<span class="ch-name">' + esc(x.title) + '<span class="ch-title">' + (pub ? 'опубликовано' : 'отклонено') + ' ' + esc(P.fmtWhen(x.reviewed_at)) + ' · ' + KIND_L[x.kind] + '</span></span>' +
        (pub ? '<button class="qbtn danger" type="button" data-mod="unpublish" data-id="' + x.id + '">Снять</button>'
             : '<button class="qbtn ok" type="button" data-mod="publish" data-id="' + x.id + '">Опубликовать</button>') + '</div>';
    }).join('');
    return ArFold.html('mod', 'На проверке', pend.length ? pend.length + ' ' + plural(pend.length, 'новое', 'новых', 'новых') : 'нет новых',
      '<p class="section-hint">Объявления из кнопки «Разместить» в боте. Автору бот сам напишет, опубликовано или нет.</p>' +
      cards + (recent ? '<div class="card">' + recent + '</div>' : ''), pend.length > 0);
  }
  function loadPhoto(el){
    var key = el.dataset.ph;
    var show = function(url){ el.style.backgroundImage = 'url(' + url + ')'; el.classList.add('ok'); el.dataset.url = url; };
    if (photoCache[key]) { show(photoCache[key]); return; }
    fetch(key.charAt(0) === 'l' ? '/api/taxi/arenda/lphoto/' + key.slice(1) : '/api/taxi/arenda/photo/' + key, { headers: P.headers(false) })
      .then(function(r){ if (!r.ok) throw new Error(); return r.blob(); })
      .then(function(b){ photoCache[key] = URL.createObjectURL(b); show(photoCache[key]); })
      .catch(function(){ el.classList.add('bad'); });
  }
  function loadPhotos(){
    document.querySelectorAll('#paneArenda [data-ph]').forEach(function(el){if(!el.closest('.ar-verified-owner:not([open]), #arContactGroups:not([open]), #arCont:not([open]), #arOwnerRating:not([open])')) loadPhoto(el);});
  }
  document.addEventListener('toggle', function(e){
    var el=e.target;
    if (!el.dataset || (!el.dataset.verowner && !el.dataset.contactowner && !el.dataset.ratingowner && el.id !== 'arContactGroups' && el.id !== 'arCont' && el.id !== 'arOwnerRating')) return;
    if (el.dataset.verowner) verifiedOpen[el.dataset.verowner]=el.open;
    if (el.dataset.contactowner) contactOpen[el.dataset.contactowner]=el.open;
    if (el.dataset.ratingowner) ratingOpen[el.dataset.ratingowner]=el.open;
    if(el.open) el.querySelectorAll('[data-ph]:not(.ok):not(.bad)').forEach(function(photo){if(!photo.closest('details:not([open])')) loadPhoto(photo);});
  }, true);
  // 02.11 владелец: при отказе автору пишем причину — «Отклонить» / «Снять» открывают поле причины (быстрые варианты + свой текст)
  var WHY = ['Нет фото машины', 'Не про такси', 'Такое объявление уже есть', 'Не указана цена'];
  function whyForm(id, action, btn){
    var host = btn.closest('.qcard') || btn.closest('.ch-row'), old = document.querySelector('#paneArenda .ar-why');
    if (old) old.remove();
    var f = document.createElement('div'); f.className = 'ar-why'; f.style.cssText = 'margin-top:10px;width:100%';
    f.innerHTML = '<div style="display:flex;flex-wrap:wrap;gap:8px;margin-bottom:8px">' + WHY.map(function(w){
        return '<button class="qbtn" type="button" data-why-pick="' + esc(w) + '" style="min-height:44px">' + esc(w) + '</button>'; }).join('') + '</div>' +
      '<textarea class="ar-why-t" rows="2" maxlength="300" style="width:100%;font:inherit;font-size:16px" placeholder="Причина — её получит автор"></textarea>' +
      '<div class="qactions"><button class="qbtn danger" type="button" data-why-go="' + action + '" data-id="' + id + '">' + (action === 'reject' ? 'Отклонить' : 'Снять') + '</button>' +
      '<button class="qbtn" type="button" data-why-cancel="1">Отмена</button></div>';
    host.appendChild(f); f.querySelector('textarea').focus();
  }
  function whyClick(b){
    var f = b.closest('.ar-why'); if (!f) return false;
    if (b.dataset.whyPick) { var t = f.querySelector('textarea'); t.value = b.dataset.whyPick; t.focus(); return true; }
    if (b.dataset.whyCancel) { f.remove(); return true; }
    if (b.dataset.whyGo) {
      var why = f.querySelector('textarea').value.trim();
      if (!why) { P.toast('Напишите причину — её получит автор', true); f.querySelector('textarea').focus(); return true; }
      moderate(b.dataset.id, b.dataset.whyGo, b, why); return true;
    }
    return false;
  }
  function moderate(id, action, btn, why){
    if (action !== 'publish' && why === undefined) { whyForm(id, action, btn); return; }
    var go = function(){
      P.busy(btn, true);
      P.api('/api/taxi/arenda/moderate', { id: +id, action: action, reason: why || '' })
        .then(function(){ var f = document.querySelector('#paneArenda .ar-why'); if (f) f.remove();
          P.toast(action === 'publish' ? 'Опубликовано — автору придёт номер' : action === 'reject' ? 'Отклонено — автору придёт причина' : 'Снято — автору придёт причина'); return reload(); })
        .catch(function(e){ P.toast(e.message, true); P.busy(btn, false); });
    };
    go();
  }

  // ---------- посещаемость + один график «Объявления | Люди» ----------
  var CHART_KEY = 'ar_chart';
  function attendance(d){
    var a = d.attendance || { d1: 0, d7: 0, total: 0, subs: 0, checked: 0, days: [] };
    var last = (a.days || [])[(a.days || []).length - 1], new1 = last ? last['new'] : 0;   // новые сегодня — жёлтым, как на графике
    return '<h2 class="section-title">Посещаемость</h2>' +
      '<div class="stat-grid">' +
        '<div class="stat-tile"><div class="stat-value">' + fmtN(a.d1) + (a.d1 ? ' <span class="ar-new1" title="новых сегодня">(' + fmtN(new1) + ')</span>' : '') + '</div><div class="stat-label">сегодня</div></div>' +
        '<div class="stat-tile"><div class="stat-value">' + fmtN(a.d7) + '</div><div class="stat-label">за 7 дней</div></div>' +
        '<div class="stat-tile"><div class="stat-value">' + fmtN(a.total) + '</div><div class="stat-label">всего в базе</div></div></div>' +
      (a.checked ? '<p class="section-hint" style="margin-top:8px">Подписаны на канал <b>' + a.subs + '</b> из ' + a.checked + ' проверенных.</p>' : '') +
      charts(d, a);
  }
  function peopleChart(a){
    var days = (a.days || []).slice(); while (days.length > 7 && !days[0].users) days.shift();
    if (!days.length) return '<div class="empty">Пока нет данных.</div>';
    var W = 300, H = 128, L = 4, R = 4, T = 14, B = 104, n = days.length, max = Math.max.apply(null, days.map(function(x){ return x.users; }).concat([1]));
    var slot = (W - L - R) / n, bw = Math.min(22, slot * 0.62), p = ['<line class="grid" x1="' + L + '" x2="' + (W - R) + '" y1="' + B + '" y2="' + B + '"/>'];
    days.forEach(function(x, i){
      var cx = L + slot * i + slot / 2, x0 = (cx - bw / 2).toFixed(1), hOld = (B - T) * (x.users - x['new']) / max, hNew = (B - T) * x['new'] / max;
      if (x.users - x['new']) p.push('<rect class="bar-job" x="' + x0 + '" y="' + (B - hOld).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(2, hOld - 1).toFixed(1) + '" rx="2"/>');
      if (x['new']) p.push('<rect class="bar-car" x="' + x0 + '" y="' + (B - hOld - hNew).toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + Math.max(2, hNew - 1).toFixed(1) + '" rx="2"/>');
      if (x.users) p.push('<text class="bar-val" x="' + cx.toFixed(1) + '" y="' + (B - hOld - hNew - 4).toFixed(1) + '">' + x.users + '</text>');
      var dd = x.day.split('-'), last = i === n - 1;
      if ((n - 1 - i) % 2 === 0) p.push('<text class="lbl lbl-x' + (last ? ' lbl-today' : '') + '" x="' + cx.toFixed(1) + '" y="' + (H - 6) + '">' + (last ? 'сег.' : dd[2] + '.' + dd[1]) + '</text>');
    });
    return '<div class="chart-head"><span class="chart-title">Люди по дням</span>' +
        '<span><span class="chart-now">' + fmtN(a.d7) + '</span><span class="chart-delta flat">за 7 дн</span></span></div>' +
      '<svg class="chart-svg" viewBox="0 0 ' + W + ' ' + H + '" role="img" aria-label="Сколько человек открывали бота по дням">' + p.join('') + '</svg>' +
      '<div class="ar-legend"><span><i style="background:var(--car)"></i>новые</span><span><i style="background:var(--job)"></i>вернулись</span></div>';
  }
  function charts(d, a){
    var cur = 'ads'; try { cur = localStorage.getItem(CHART_KEY) || 'ads'; } catch(e){}
    var btn = function(v, l){ return '<button type="button" role="tab" data-chart="' + v + '" class="' + (cur === v ? 'is-on' : '') + '" aria-selected="' + (cur === v) + '">' + l + '</button>'; };
    return '<div class="chart-card" style="margin-top:10px">' +
      '<div class="seg" role="tablist" aria-label="Что показать на графике" style="margin:0 0 10px">' + btn('ads', 'Объявления') + btn('people', 'Посещаемость') + '</div>' +
      '<div data-cpane="ads"' + (cur === 'ads' ? '' : ' hidden') + '>' + daysChart(d) + '</div>' +
      '<div data-cpane="people"' + (cur === 'people' ? '' : ' hidden') + '>' + peopleChart(a) + '</div></div>';
  }

  // ---------- откуда собираем ----------
  var COPY_SVG = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><rect x="9" y="9" width="11" height="11" rx="2"/><path d="M5 15V6a2 2 0 012-2h9"/></svg>';
  function copyText(t){
    if (navigator.clipboard && navigator.clipboard.writeText) return navigator.clipboard.writeText(t);
    return new Promise(function(res, rej){
      var a = document.createElement('textarea'); a.value = t; a.style.cssText = 'position:fixed;opacity:0'; document.body.appendChild(a); a.select();
      try { document.execCommand('copy') ? res() : rej(); } catch(e){ rej(e); } a.remove();
    });
  }
  function sources(d){
    var list = d.sources || [], on = list.filter(function(s){ return s.active; }).length;
    var rows = list.map(function(s){
      var sub;
      if (!s.active) sub = 'выключен · в базе ' + fmtN(s.posts) + ' ' + plural(s.posts, 'пост', 'поста', 'постов');
      else if (!s.last_run_at) sub = 'добавлен — соберём ночью, сразу за 7 дней';
      else if (s.last_ok === false) sub = 'ошибка сбора: ' + (s.last_error || '?');
      else sub = fmtN(s.live) + ' в ленте · сбор ' + P.fmtWhen(s.last_run_at);
      var bad = s.active && s.last_ok === false;
      var url = 'https://t.me/' + s.username;
      return '<div class="ch-row ar-src' + (s.active ? '' : ' off') + '">' +
        '<span class="ar-dot ' + (!s.active ? 'idle' : bad ? 'bad' : s.last_run_at ? '' : 'warn') + '" aria-hidden="true"></span>' +
        '<span class="ch-name"><span class="ar-src-title">' + esc(s.title || '@' + s.username) + '</span>' +
          '<span class="ar-src-url"><a class="ar-src-link" href="' + url + '" data-tg="' + url + '" target="_blank" rel="noopener">t.me/' + esc(s.username) + '</a>' +
          '<button type="button" class="ar-copy" data-copy="' + url + '" aria-label="Скопировать ссылку на ' + esc(s.username) + '">' + COPY_SVG + '</button></span>' +
          '<span class="ch-title' + (bad ? ' ar-src-err' : '') + '">' + esc(sub) + '</span></span>' +
        '<span class="ar-src-num"><b>' + fmtN(s.posts) + '</b>' +
          '<span class="' + (s.day ? 'up' : '') + '">' + (s.day ? '+' + fmtN(s.day) : '0') + ' за сутки</span></span>' +
        (s.active
          ? '<button class="qbtn danger" type="button" data-srcoff="' + esc(s.username) + '" aria-label="Выключить ' + esc(s.username) + '">' + P.icon('trash') + '</button>'
          : '<button class="qbtn ok" type="button" data-srcon="' + esc(s.username) + '">Включить</button>') +
      '</div>';
    }).join('');
    return '<button class="ar-back" id="arSrcBack" type="button">' + ico('back') + 'Назад</button>' +
      '<h2 class="section-title">Откуда собираем <span class="count">' + on + ' ' + plural(on, 'источник', 'источника', 'источников') + '</span></h2>' +
      '<p class="section-hint">Каналы и группы, которые бот читает ночью. Новый источник забираем сразу за неделю.</p>' +
      '<div class="card">' + (rows || '<div class="empty">Источников нет — добавь первый.</div>') +
        '<div class="add-row">' +
          '<label class="sr-only" for="arSrcInput">Канал или группа: @username или ссылка</label>' +
          '<input type="text" id="arSrcInput" placeholder="@username или t.me/…" autocomplete="off" autocapitalize="off" spellcheck="false">' +
          '<button class="qbtn primary ar-add" type="button" id="arSrcAdd">' + P.icon('plus') + 'Добавить</button>' +
        '</div></div';
  }

  // ---------- конвейер ----------
  function pipeline(d){
    var p = d.pipeline, s = d.swipes;
    var rows = [
      [p.api_ok===true ? '' : p.api_ok===false?'bad':'idle', 'Мини-апп', p.api_ok===true ? 'отвечает' : p.api_ok===false?'не отвечает':'не проверен'],
      [p.bot_ok === null ? 'idle' : p.bot_ok ? '' : 'bad', 'Бот @BY_Taxi_Bot', p.bot_ok === null ? 'статус неизвестен' : p.bot_ok ? 'запущен' : 'остановлен — проверь by.arenda.bot'],
      ['', 'Сбор постов ночью', (p.last_collect ? 'последний ' + P.fmtWhen(p.last_collect) : 'ещё не было') + (p.next_collect ? ' · следующий ' + P.fmtWhen(p.next_collect) : ' · расписание недоступно') + ' · всего ' + fmtN(p.posts)],
      [p.pending > 0 ? 'warn' : '', 'Разбор моделью', (p.pending ? 'ждут разбора ' + fmtN(p.pending) + ' · ' : 'всё разобрано · ') + (p.next_structure ? 'следующий ' + P.fmtWhen(p.next_structure) : 'расписание недоступно') +
        (p.last_structure ? ' · последний ' + P.fmtWhen(p.last_structure) : '')],
      [p.disk_gb == null ? 'idle' : p.disk_gb < 5 ? 'bad' : p.disk_gb < 10 ? 'warn' : '', 'Диск VPS', p.disk_gb == null ? 'не удалось узнать' : 'свободно ' + p.disk_gb + ' ГБ' + (p.disk_gb < 5 ? ' — мало места' : '')],
      [p.client_errors_today ? 'warn' : '', 'Ошибки на телефоне', p.client_errors_today ? p.client_errors_today + ' сегодня — client_errors.log' : 'сегодня не было'],
      [s.likes + s.skips ? '' : 'idle', 'Активность всех пользователей', s.likes + s.skips ? 'свайпов ' + fmtN(s.likes + s.skips) + ' · в избранном за всё время ' + fmtN(s.likes) + (s.last_at ? ' · ' + P.fmtAgo(s.last_at) : '') : 'пока нет свайпов']
    ];
    return '<h2 class="section-title">Конвейер</h2>' +
      '<p class="section-hint">Сбор и разбор на сервере по расписанию.</p>' +
      '<div class="card">' + rows.map(function(r){
        return '<div class="ar-pipe"><span class="ar-dot ' + r[0] + '" aria-hidden="true"></span><div class="ar-pipe-body">' +
          '<div class="ar-pipe-name">' + r[1] + '</div><div class="ar-pipe-sub">' + esc(r[2]) + '</div></div></div>';
      }).join('') + '</div>';
  }

  var screen = 'main';        // 'main' | 'sources' — источники открываются отдельным экраном по кнопке в шапке
  // 09.10 (владелец): карточки «Приглашённые владельцы» — в блоке «Контакты»; на главной только напоминание, если кто-то ждёт решения
  function invWait(d){
    var n = (d.invites || []).filter(function(x){ return x.status === 'pending'; }).length;
    return n ? '<button class="ar-open sec" id="arCtInv" type="button" style="width:100%;margin-top:12px">' + ico('phone') +
      'Приглашённые владельцы ждут решения: ' + n + ' → Контакты</button>' : '';
  }
  // 19.11 (владелец): плитка «новых сегодня» раскрывает список новых — фото, №, модель, цена и «Открыть» в приложении
  var newSt = { open: false, day: 'today', items: {}, err: '' };
  var NEW_KIND = { car_rent: 'машина', driver_wanted: 'вакансия', driver_seeking: 'водитель' };
  var NEW_PER = { day: 'сутки', week: 'неделя', month: 'месяц', hour: 'час' };
  function newList(){
    if (!newSt.open) return '';
    var it = newSt.items[newSt.day], esc = P.esc;
    var seg = [['today', 'Сегодня'], ['yesterday', 'Вчера']].map(function(x){
      var on = newSt.day === x[0];
      return '<button type="button" role="tab" data-newday="' + x[0] + '" class="' + (on ? 'is-on' : '') + '" aria-selected="' + on + '">' + x[1] + '</button>';
    }).join('');
    var body = newSt.err ? '<div class="empty">' + esc(newSt.err) + '</div>' :
      !it ? '<div class="empty">Загружаю…</div>' :
      !it.length ? '<div class="empty">' + (newSt.day === 'today' ? 'Сегодня новых пока нет.' : 'Вчера новых не было.') + '</div>' :
      it.map(function(x){
        var link = 'https://t.me/BY_Taxi_Bot?startapp=n' + x.no;
        var price = x.price ? fmtN(x.price) + ' р.' + (NEW_PER[x.period] ? '/' + NEW_PER[x.period] : '') : '';
        return '<div class="ar-new-row">' +
          '<span class="ar-new-ph' + (x.photo ? '' : ' none') + '"' + (x.photo ? ' data-ph="l' + x.no + '"' : '') + ' aria-hidden="true">' + (x.photo ? '' : ico('car')) + '</span>' +
          '<div class="ar-new-txt"><div class="ar-new-t">' + P.listingLink(x.no) + ' · ' + esc(x.title) + '</div>' +
            '<div class="ar-new-s">' + esc([price, NEW_KIND[x.kind] || '', x.source + ' · ' + x.at].filter(Boolean).join(' · ')) + '</div></div>' +
          '<a class="qbtn primary ar-new-open" href="' + link + '" data-tg="' + link + '" target="_blank" rel="noopener" aria-label="Открыть №' + x.no + ' в приложении">Открыть</a></div>';
      }).join('');
    return '<div class="ar-new-list" id="arNewList"><div class="seg" role="tablist" aria-label="За какой день">' + seg + '</div>' + body + '</div>';
  }
  function newLoad(){
    var day = newSt.day;
    if (newSt.items[day]) { render(); return; }
    newSt.err = ''; render();
    P.api('/api/taxi/arenda/new?day=' + day)
      .then(function(r){ newSt.items[day] = r.items || []; })
      .catch(function(e){ newSt.err = e.message || 'Не загрузилось'; })
      .then(function(){ if (newSt.open) render(); });
  }

  function attention(d){
    var listings = (d.moderation || []).filter(function(x){ return x.status === 'pending'; }).length;
    var reports = (d.reports || []).length;
    var calls = d.owners ? (d.owners.claims || []).length : 0;
    var invites = (d.invites || []).filter(function(x){ return x.status === 'pending'; }).length;
    var rows = [['mod', 'Объявления на проверке', listings, listings === 30 ? '+' : ''],
      ['rep', 'Карточки с жалобами', reports, reports === 50 ? '+' : ''],
      ['own', 'Подтвердить номера', calls, ''], ['inv', 'Приглашённые владельцы', invites, invites === 100 ? '+' : ''],
      ['ads', 'Реклама заканчивается за 48 ч', d.ads_ending || 0, '']].filter(function(row){ return row[2] > 0; });
    return '<section class="qcard ar-attention" aria-labelledby="arAttentionTitle"><h2 id="arAttentionTitle">Требует внимания</h2>' +
      (rows.length ? rows.map(function(row){
        return '<button type="button" class="qbtn" data-attention="' + row[0] + '">' +
          '<span>' + row[1] + '</span><strong>' + fmtN(row[2]) + row[3] + '</strong></button>';
      }).join('') : '<p>Открытых дел нет</p>') + '</section>';
  }

  function openAttention(key){
    if (key === 'ads') {
      setTab('admin', true);
      ArManage.show('ending_ads');
      window.scrollTo(0, 0);
      return;
    }
    if (key === 'inv') {
      var contacts = $('arCtInv');
      if (contacts) contacts.click();
      return;
    }
    var target = document.querySelector(key === 'own' ? '#paneArenda .ar-own-claim' :
      '#paneArenda [data-fold="' + key + '"]');
    if (!target) return;
    if (target.getAttribute('aria-expanded') === 'false' && window.ArFold) ArFold.click(target);
    if (target.dataset.fold) target.focus({preventScroll:true});
    target.scrollIntoView({block:'start'});
    loadPhotos();
  }

  function render(){
    var d = data, pane = $('paneArenda');
    var first = !pane.dataset.done;
    var inp = $('arSrcInput'), typed = inp ? inp.value : '', focused = inp && document.activeElement === inp;   // не терять набранное при автообновлении
    var hasPending = (d.moderation || []).some(function(x){ return x.status === 'pending'; });
    if (pane.querySelector('.ar-why')) return;   // открыто поле причины отказа — автообновление его не стирает
    if (screen === 'contacts') { if (window.ArContacts && ArContacts.invChanged) ArContacts.invChanged(); return; }   // экран контактов живёт сам; обновляем только блок приглашённых
    if (screen === 'verified') { pane.innerHTML = verifiedScreen(d); loadPhotos(); return; }
    if (screen === 'sources') { pane.innerHTML = sources(d); var ni0 = $('arSrcInput'); if (ni0) { ni0.value = typed; if (focused) ni0.focus(); } return; }
    pane.innerHTML = attention(d) + hero(d) + (hasPending ? moderation(d) : '') +
      '<div class="stat-grid" style="margin-top:12px">' +
        '<button type="button" class="stat-tile ar-new-tile" id="arNewBtn" aria-expanded="' + newSt.open + '" aria-controls="arNewList">' +
          '<div class="stat-value">+' + fmtN(d.fresh.today) + '</div><div class="stat-label">новых сегодня <span class="ar-new-chev" aria-hidden="true">' + (newSt.open ? '▴' : '▾') + '</span></div></button>' +
        '<div class="stat-tile"><div class="stat-value">' + fmtN(d.leads.n7) + '</div><div class="stat-label">заявок за 7 дней</div></div>' +
        '<div class="stat-tile"><div class="stat-value">' + fmtN(d.swipes.likes) + '</div><div class="stat-label">в избранном</div></div>' +
      '</div>' + newList() +
      invWait(d) + ownerRating(d) + attendance(d) + contacts(d) + favTop(d) + promoStats(d) + reactions(d) + subs(d) +
      ((d.owners && d.owners.claims.length) ? ArOwners.html(d) : '') +
      ((d.reports && d.reports.length && window.ArReports) ? ArReports.html(d) : '') +
      (window.ArHelper ? ArHelper.html(d) : '') +
      (hasPending ? '' : moderation(d)) + prices(d) +
      ranks('Модели в аренде', 'По числу активных объявлений. Справа — медианная цена за неделю.', d.models, function(x){ return x.med ? '<div class="ar-rank-price">' + x.med + ' BYN</div>' : ''; }) +
      parkStats(d) +
      leads(d) + pipeline(d);
    if (first) { pane.dataset.done = 1; if (!reduce) { pane.classList.add('in'); setTimeout(function(){ pane.classList.remove('in'); }, 900); } }
    countUp(); loadPhotos();
    var ni = $('arSrcInput'); if (ni) { ni.value = typed; if (focused) ni.focus(); }
  }

  function addSource(){
    var inp = $('arSrcInput'), v = inp.value.trim(), btn = $('arSrcAdd');
    if (!v) { P.toast('Впиши @username или ссылку на канал', true); inp.focus(); return; }
    P.busy(btn, true);
    P.api('/api/taxi/arenda/sources', { identifier: v })
      .then(function(r){ inp.value = ''; P.toast(r.status === 'reactivated' ? 'Источник снова включён' : 'Добавлено — соберём ночью за неделю'); return reload(); })
      .catch(function(e){ P.toast(e.message, true); })
      .then(function(){ P.busy($('arSrcAdd'), false); });
  }
  function toggleSource(name, on){
    return P.api('/api/taxi/arenda/sources', { identifier: name, active: on })
      .then(function(){ P.toast(on ? 'Источник включён' : 'Источник выключен — ночью его не читаем'); return reload(); })
      .catch(function(e){ P.toast(e.message, true); });
  }
  function reload(){ return load(); }

  function skeleton(){ $('paneArenda').innerHTML = '<div class="ar-skel" aria-label="Загрузка"></div>'; }

  function load(){
    if (loading) return loading;
    loading = P.api('/api/taxi/arenda').then(function(d){ data = d; TaxiOverview.setArenda(d); render(); })
      .catch(function(e){ TaxiOverview.failed('arenda'); if (!data) $('paneArenda').innerHTML = '<div class="error">' + esc(e.message) + '</div>'; else P.toast(e.message, true); })
      .then(function(){ loading = false; });
    return loading;
  }

  function onClick(e){
    var b = e.target.closest('button');
    if (b && b.id==='arRatingPending') { P.haptic('select'); ratingPending=!ratingPending; if(ratingPending) ratingFilter='all'; boxOpen.arOwnerRating=true; render(); var pendingButton=$('arRatingPending'); if(pendingButton) pendingButton.focus({preventScroll:true}); return; }
    if (b && b.dataset.ratingfilter) { P.haptic('select'); ratingFilter=b.dataset.ratingfilter; boxOpen.arOwnerRating=true; render(); var next=document.querySelector('[data-ratingfilter="'+ratingFilter+'"]'); if(next) next.focus({preventScroll:true}); return; }
    if (b && (b.dataset.contactPeriod || b.dataset.contactKind || b.dataset.contactVerified)) {
      var key=b.dataset.contactPeriod?'period':b.dataset.contactKind?'kind':'verified', value=b.dataset['contact'+key.charAt(0).toUpperCase()+key.slice(1)];
      if(key==='period') contactPeriod=value; else if(key==='kind') contactKind=value; else contactVerified=value;
      P.haptic('select'); render(); var next=document.querySelector('[data-contact-'+key+'="'+value+'"]'); if(next) next.focus({preventScroll:true}); return;
    }
    if (b && b.dataset.attention) { P.haptic('light'); openAttention(b.dataset.attention); return; }
    if (b && b.id === 'arSrcAdd') { addSource(); return; }
    if (b && b.id === 'arNewBtn') { P.haptic('light'); newSt.open = !newSt.open; newSt.items = {}; if (newSt.open) newLoad(); else render(); return; }
    if (b && b.dataset.newday) { P.haptic('select'); newSt.day = b.dataset.newday; newLoad(); return; }
    if (b && (b.id === 'arCtBtn' || b.id === 'arCtInv')) { P.haptic('light'); screen = 'contacts'; window.scrollTo(0, 0); ArContacts.open($('paneArenda'), function(){ screen = 'main'; render(); window.scrollTo(0, 0); }, function(){ return data; }); return; }
    if (b && window.ArContacts && ArContacts.active() && ArContacts.click(b)) return;
    if (b && b.id === 'arVerifiedBtn') { P.haptic('light'); screen = 'verified'; verifiedFilter = 'all'; render(); window.scrollTo(0,0); load(); return; }
    if (b && b.id === 'arVerifiedBack') { P.haptic('light'); screen = 'main'; render(); window.scrollTo(0,0); $('arVerifiedBtn').focus(); return; }
    if (b && b.dataset.verfilter) { P.haptic('select'); verifiedFilter = b.dataset.verfilter; render(); var next = document.querySelector('[data-verfilter="'+verifiedFilter+'"]'); if(next) next.focus({preventScroll:true}); return; }
    if (b && b.id === 'arSrcBtn') { P.haptic('light'); screen = 'sources'; render(); window.scrollTo(0, 0); return; }
    if (b && b.id === 'arSrcBack') { P.haptic('light'); screen = 'main'; render(); window.scrollTo(0, 0); return; }
    if (b && b.dataset.copy) { copyText(b.dataset.copy).then(function(){ P.haptic('light'); P.toast('Ссылка скопирована'); }, function(){ P.toast('Не получилось скопировать', true); }); return; }
    var tl = e.target.closest('a[data-tg]');
    if (tl && window.Telegram && Telegram.WebApp && Telegram.WebApp.openTelegramLink) { e.preventDefault(); Telegram.WebApp.openTelegramLink(tl.dataset.tg); return; }
    if (b && b.dataset.favp) {                        // «Топ избранного»: период
      P.haptic('select'); try { localStorage.setItem(FAV_KEY, b.dataset.favp); } catch(er){}
      var fp = b.closest('.seg'); fp.querySelectorAll('[data-favp]').forEach(function(x){ var on = x === b; x.classList.toggle('is-on', on); x.setAttribute('aria-selected', on); });
      var fb = $('arFavBody'); if (fb) { var tmp = document.createElement('div'); tmp.innerHTML = favTop(data); var nb = tmp.querySelector('#arFavBody'); if (nb) fb.innerHTML = nb.innerHTML; }
      return;
    }
    if (b && b.dataset.chart) {                       // график: объявления ↔ посещаемость
      P.haptic('select'); try { localStorage.setItem(CHART_KEY, b.dataset.chart); } catch(er){}
      var card = b.closest('.chart-card');
      card.querySelectorAll('[data-chart]').forEach(function(x){ var on = x === b; x.classList.toggle('is-on', on); x.setAttribute('aria-selected', on); });
      card.querySelectorAll('[data-cpane]').forEach(function(x){ x.hidden = x.dataset.cpane !== b.dataset.chart; });
      return;
    }
    if (b && whyClick(b)) { P.haptic('light'); return; }
    if (b && b.dataset.mod) { P.haptic('light'); moderate(b.dataset.id, b.dataset.mod, b); return; }
    if (b && window.ArOwners && ArOwners.click(b, reload)) { P.haptic('light'); return; }
    if (b && b.id === 'arFindOpen') {
      P.haptic('light'); setTab('admin', true); window.scrollTo(0, 0); $('pultTabAdmin').focus(); return;
    }
    if (b && window.ArFold && ArFold.click(b)) { P.haptic('light'); return; }
    if (b && window.ArReports && ArReports.click(b, reload)) { P.haptic('light'); return; }
    if (b && window.ArHelper && ArHelper.click(b, reload)) { P.haptic('light'); return; }
    if (b && window.ArInvites && ArInvites.click(b, reload)) { P.haptic('light'); return; }
    var ph = e.target.closest('.ar-mod-ph.ok');
    if (ph) { window.open(ph.dataset.url, '_blank'); return; }
    if (b && b.dataset.srcoff) {
      var off = b.dataset.srcoff;
      P.confirmAsync('Выключить @' + off + '? Объявления из него останутся в ленте, новые собирать не будем.').then(function(ok){ if (ok) toggleSource(off, false); });
      return;
    }
    if (b && b.dataset.srcon) { toggleSource(b.dataset.srcon, true); return; }
    var link = e.target.closest('.ar-src-link');
    if (link && P.tg && P.tg.openTelegramLink) { e.preventDefault(); P.tg.openTelegramLink(link.href); return; }
    var a = e.target.closest('#arOpen');
    if (a && P.tg && P.tg.openTelegramLink) { e.preventDefault(); P.haptic('light'); P.tg.openTelegramLink(a.href); }
  }

  function start(){
    $('pultTabs').addEventListener('click', function(e){
      var b = e.target.closest('button'); if (!b || b.classList.contains('is-on')) return;
      P.haptic('select'); setTab(b.dataset.tab, true);
    });
    $('paneArenda').addEventListener('click', onClick);
    $('paneArenda').addEventListener('change', function(e){ if (window.ArContacts && ArContacts.active()) ArContacts.change(e); });
    $('paneArenda').addEventListener('keydown', function(e){ if (e.key === 'Enter' && e.target.id === 'arSrcInput') { e.preventDefault(); addSource(); } });
    var admin = $('paneArendaAdmin');
    admin.addEventListener('click', function(e){
      var b = e.target.closest('button'); if (b && ArFind.click(b)) P.haptic('light');
    });
    admin.addEventListener('keydown', ArFind.key);
    admin.addEventListener('input', ArFind.input);
    function autoLoad(){if(!document.hidden && (!$('paneOverview').classList.contains('hidden') || (!$('paneArenda').classList.contains('hidden') && !document.activeElement.closest('input,textarea,select,button')))) load();}
    document.addEventListener('visibilitychange', autoLoad);
    setInterval(autoLoad, 120000);
    TaxiOverview.init({navigate:function(tab){setTab(tab,true);},attention:function(key){if(screen==='contacts')ArContacts.close();screen='main';if(data)render();setTab('arenda',true);if(key==='sources')$('arSrcBtn').click();else openAttention(key);},chats:function(key){setTab('chats',true);if(key==='queue'){TaxiChats.closeSource();$('txQueueTitle').scrollIntoView();}else $('txSrcBtn').click();},refresh:function(){return Promise.all([load(),TaxiChats.reload()]);},back:function(){if(!$('paneChats').classList.contains('hidden')&&TaxiChats.closeSource())return true;if(!$('paneArenda').classList.contains('hidden')&&screen!=='main'){if(screen==='contacts'&&ArContacts.close())return true;screen='main';render();window.scrollTo(0,0);return true;}if($('paneOverview').classList.contains('hidden')){setTab('overview',true);return true;}return false;}});
    ArFind.setPhotoLoader(loadPhoto);
    setTab(getTab(), false);
    ArFind.init();
  }

  // пульт показывается только после проверки доступа (P.boot в taxi.js снимает .hidden с #app) — ждём этого
  var app = $('app');
  if (!app.classList.contains('hidden')) start();
  else new MutationObserver(function(_m, obs){ if (!app.classList.contains('hidden')) { obs.disconnect(); start(); } })
    .observe(app, { attributes: true, attributeFilter: ['class'] });
})();
