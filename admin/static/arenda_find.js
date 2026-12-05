/* изменено 2026-11-25 21:43 */
/* Пульт → Админка: найти карточку по номеру, перенести между лентами аренды или решить жалобу.
   Ссылка /arenda?no=3850 по-прежнему открывает нужную карточку. */
window.ArFind = (function(){
  var P = Pult, esc = P.esc, loadPhoto;
  var st = { no: '', card: null, err: '', busy: false, request: 0, photosOpen: false };
  var sections = { car_rent: 'Аренда под такси', car_own: 'Для доставки и себя' };
  function price(c){
    if (!c.price) return '';
    var per = { day: 'сутки', week: 'неделя', month: 'месяц', hour: 'час' }[c.period];
    return c.price + ' р.' + (per ? '/' + per : '');
  }
  function adHtml(c){
    if (!c.ad_allowed && !c.ad_until) return '';
    var status = ArManage.adLabel(c) || 'Метка выключена';
    return '<div class="ar-admin-promo"><h3>Партнёр сервиса</h3><p>' + esc(status) + '</p>' +
      (c.ad_allowed ? '<label for="arAdDay">Последний день показа</label><input id="arAdDay" type="date">' : '') +
      '<div class="ar-admin-actions">' +
      (c.ad_allowed ? '<button class="qbtn primary" type="button" data-find="ad-on" data-no="' + c.no + '">Назначить срок</button>' : '') +
      (c.ad_until ? '<button class="qbtn" type="button" data-find="ad-off" data-no="' + c.no + '">Снять метку</button>' : '') +
      '<a class="qbtn" href="https://t.me/BY_Taxi_Bot?startapp=n' + c.no + '" target="_blank" rel="noopener">В приложении</a></div></div>';
  }
  function photosHtml(c, allowed){
    if (!allowed || !sections[c.section]) return '';
    if (!c.photo_count) return '<p class="ar-admin-ad-state">У карточки нет фото</p>';
    var toggle = '<button type="button" class="qbtn" data-find="photo-toggle" aria-expanded="' + st.photosOpen +
      '" aria-controls="arFindPhotos">Фото · ' + esc(c.photo_count) + '</button>';
    var items = [];
    if (st.photosOpen) for (var i = 0; i < c.photo_count; i++) {
      var attrs = ' data-no="' + esc(c.no) + '" data-index="' + i + '"';
      items.push('<div class="ar-photo-edit"><span class="ar-photo-edit-img" data-ph="l' + esc(c.no) +
        '?index=' + i + '&amp;revision=' + esc(c.photo_revision) + '" aria-hidden="true"></span><div>' +
        '<p>Фото ' + (i + 1) + (i === 0 ? ' · первое' : '') + '</p><div class="ar-admin-actions">' +
        (i === 0 ? '' : '<button type="button" class="qbtn" data-find="photo-first"' + attrs + '>Сделать первым</button>') +
        '<button type="button" class="qbtn" data-find="photo-remove"' + attrs + '>Убрать фото</button></div></div></div>');
    }
    return '<section class="ar-photo-editor">' + toggle + '<div id="arFindPhotos"' +
      (st.photosOpen ? '' : ' hidden') + '>' + items.join('') + '</div></section>';
  }
  function cardHtml(c){
    var state = c.merged_into ? 'склеено с ' + P.listingLink(c.merged_into) : (c.preview ? 'предпросмотр' : !c.active ? 'снято' : c.held ? 'скрыто' : 'в ленте');
    var off = !c.active || c.preview || c.held || c.merged_into;
    var target = c.section === 'car_rent' ? 'car_own' : 'car_rent';
    var move = sections[c.section] && !off
      ? '<button class="qbtn primary" type="button" data-find="move" data-section="' + target + '" data-no="' + c.no + '">' +
        (target === 'car_own' ? 'Перенести в доставку' : 'Перенести в аренду под такси') + '</button>'
      : '';
    return '<div class="ar-find-card"><div class="ar-rep-top"><span class="qtime">' + P.listingLink(c.no) + '</span>' +
        '<span class="ar-lead-kind' + (off ? ' held' : '') + '">' + state + '</span></div>' +
      '<div class="ar-rep-title">' + esc(c.title || 'без названия') + '</div>' +
      '<div class="ar-lead-for">' + esc([sections[c.section], price(c), c.reports ? 'жалоб: ' + c.reports : ''].filter(Boolean).join(' · ') || '—') + '</div>' +
      '<div class="ar-lead-msg ar-rep-where">' + esc(c.phone || 'без телефона') + '<br>' + esc(c.where) + '</div>' +
      '<div class="qactions">' + move + '<button class="qbtn ok" type="button" data-find="restore" data-no="' + c.no + '">Оставить в ленте</button>' +
        '<button class="qbtn danger" type="button" data-find="remove" data-no="' + c.no + '">Снять из ленты</button></div>' + photosHtml(c, !off) + adHtml(c) + '</div>';
  }
  function html(){
    return '<div class="qcard ar-find"><h2 class="section-title" style="margin:0 0 10px">Найти по номеру</h2>' +
      '<div class="add-row"><label class="sr-only" for="arFindInp">Номер объявления</label>' +
      '<input type="text" id="arFindInp" inputmode="numeric" placeholder="№ объявления" autocomplete="off" value="' + esc(st.no) + '">' +
      '<button class="qbtn primary ar-add" type="button" id="arFindBtn">Найти</button></div>' +
      (st.err ? '<div class="ar-find-err" role="alert">' + esc(st.err) + '</div>' : '') + (st.card ? cardHtml(st.card) : '') + '</div>';
  }
  function paint(){
    var el = document.querySelector('#paneArendaAdmin .ar-find');
    if (!el) return;
    var tmp = document.createElement('div'); tmp.innerHTML = html();
    var inp = el.querySelector('#arFindInp'), focused = inp && document.activeElement === inp;
    var start = focused ? inp.selectionStart : 0, end = focused ? inp.selectionEnd : 0;
    el.innerHTML = tmp.firstChild.innerHTML;
    if (loadPhoto) el.querySelectorAll('.ar-photo-edit-img[data-ph]').forEach(loadPhoto);
    if (focused) { var n = el.querySelector('#arFindInp'); n.focus(); n.setSelectionRange(start, end); }
  }
  function find(no){
    no = String(no || '').replace(/\D/g, '');
    var request = ++st.request;
    if (st.no !== no) st.photosOpen = false;
    st.no = no; st.card = null; st.err = '';
    if (!no) { st.err = 'Впиши номер объявления'; paint(); return Promise.resolve(); }
    paint();
    return P.api('/api/taxi/arenda/listing?no=' + encodeURIComponent(no))
      .then(function(c){ if (request === st.request) st.card = c; })
      .catch(function(e){ if (request === st.request) st.err = e.status === 404 ? 'Объявления №' + no + ' нет' : e.message; })
      .then(function(){ if (request === st.request) paint(); });
  }
  function move(b, no){
    var section = b.dataset.section, request = st.request;
    var target = section === 'car_own' ? 'в «Для доставки и себя»' : 'в «Аренду под такси»';
    st.busy = true;
    P.confirmAsync('Перенести объявление №' + no + ' ' + target + '?').then(function(yes){
      if (!yes || request !== st.request) return;
      P.busy(b, true);
      return P.api('/api/taxi/arenda/listing/move', { no: no, section: section })
        .then(function(){
          P.toast('Объявление №' + no + ' перенесено ' + target);
          ArManage.refresh();
          if (request === st.request && (!b.dataset.listMove || (st.card && st.card.no === no))) return find(no);
        });
    }).catch(function(e){ P.toast(e.message, true); })
      .finally(function(){ st.busy = false; P.busy(b, false); });
  }
  function advertising(b){
    var no = +b.dataset.no, request = st.request;
    var on = b.dataset.find === 'ad-on', field = document.getElementById('arAdDay');
    var day = on && field ? field.value : null;
    if (on && !day) { P.toast('Выберите последний день показа', true); if (field) field.focus(); return; }
    st.busy = true;
    var question = on ? 'Показывать метку у №' + no + ' по ' + day.split('-').reverse().join('.') + ' включительно?' :
      'Снять метку «Партнёр сервиса» у №' + no + '?';
    P.confirmAsync(question).then(function(yes){
      if (!yes || request !== st.request) return;
      P.busy(b, true);
      return P.api('/api/taxi/arenda/listing/ad', { no:no, last_day:day }).then(function(){
        P.toast(on ? 'Срок рекламы сохранён' : 'Рекламная метка снята');
        ArManage.refresh();
        if (request === st.request) return find(no);
      });
    }).catch(function(e){ P.toast(e.message, true); })
      .finally(function(){ st.busy = false; P.busy(b, false); });
  }
  function editPhoto(b){
    var card = st.card, request = st.request, index = +b.dataset.index;
    if (!card || card.no !== +b.dataset.no) return;
    var remove = b.dataset.find === 'photo-remove', action = remove ? 'remove' : 'first';
    st.busy = true;
    P.confirmAsync((remove ? 'Убрать фото ' : 'Поставить первым фото ') + (index + 1) + ' в объявлении №' + card.no + '?')
      .then(function(yes){
        if (!yes || request !== st.request) return;
        P.busy(b, true);
        return P.api('/api/taxi/arenda/listing/photo', {no:card.no, index:index, revision:card.photo_revision, action:action})
          .then(function(){
            P.toast(remove ? 'Фото убрано' : 'Первое фото изменено');
            ArManage.refresh();
            if (request === st.request) return find(card.no);
          });
      }).catch(function(e){ P.toast(e.message, true); if (e.status === 409 && request === st.request) return find(card.no); })
      .finally(function(){ st.busy = false; P.busy(b, false); });
  }
  function click(b){
    if (b.id === 'arFindBtn') { var i = document.getElementById('arFindInp'); find(i && i.value); return true; }
    if (!b.dataset.find) return false;
    if (st.busy) return true;
    if (b.dataset.find === 'photo-toggle') {
      st.photosOpen = !st.photosOpen; paint();
      var toggle = document.querySelector('[data-find="photo-toggle"]');
      if (toggle) toggle.focus({preventScroll:true});
      return true;
    }
    if (b.dataset.find === 'photo-first' || b.dataset.find === 'photo-remove') { editPhoto(b); return true; }
    if (b.dataset.find === 'ad-on' || b.dataset.find === 'ad-off') { advertising(b); return true; }
    if (b.dataset.find === 'move') { move(b, +b.dataset.no); return true; }
    var ok = b.dataset.find === 'restore', no = +b.dataset.no;
    P.confirmAsync(ok ? 'Оставить №' + no + ' в ленте?' : 'Снять №' + no + ' из ленты? Водители его больше не увидят.').then(function(yes){
      if (!yes) return;
      P.busy(b, true);
      P.api('/api/taxi/arenda/report', { no: no, action: b.dataset.find })
        .then(function(){ P.toast(ok ? 'Оставлено в ленте' : 'Снято из ленты'); ArManage.refresh(); return find(no); })
        .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
    });
    return true;
  }
  function key(e){
    if (e.key === 'Enter' && e.target.id === 'arFindInp') { e.preventDefault(); find(e.target.value); return true; }
    return false;
  }
  function input(e){
    if (e.target.id !== 'arFindInp' || st.no === e.target.value) return;
    st.no = e.target.value;
    st.photosOpen = false;
    ++st.request;
    if (st.card || st.err) { st.card = null; st.err = ''; paint(); }
  }
  function init(){                                   // пульт открыт по ссылке /arenda?no=3850 — сразу показать карточку
    var m = /[?&]no=(\d+)/.exec(location.search);
    if (m) ArManage.open(m[1]);
  }
  return { html: html, click: click, key: key, input: input, init: init, find: find, price: price, setPhotoLoader: function(fn){ loadPhoto = fn; } };
})();
