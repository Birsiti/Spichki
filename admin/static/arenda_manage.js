/* изменено 2026-11-25 21:52 */
window.ArManage = (function(){
  var P = Pult, esc = P.esc;
  var filters = { car_rent: 'Аренда', car_own: 'Доставка', driver_wanted: 'Парки', ads: 'Реклама' };
  var host, list, buttons, input, detail, nextButton, campaigns, photoObserver, loadPhoto;
  var section = 'live_ads', query = '', cursor = null, request = 0;

  function adLabel(card){
    if (!card.ad_until) return '';
    var until = new Date(card.ad_until);
    var stamp = until.toLocaleString('ru-RU', {
      timeZone: 'Europe/Minsk', day:'2-digit', month:'2-digit', hour:'2-digit', minute:'2-digit'
    });
    var status = card.ad_live ? 'Реклама до ' : (until > new Date() ? 'Показ остановлен · до ' : 'Реклама закончилась · ');
    return status + stamp;
  }
  function row(card){
    var price = ArFind.price(card);
    var tag = adLabel(card);
    var target = card.section === 'car_rent' ? 'car_own' : 'car_rent';
    var canMove = section !== 'live_ads' && section !== 'ads' && section !== 'ending_ads' && card.active && (card.section === 'car_rent' || card.section === 'car_own');
    var cover = card.section === 'driver_wanted' && card.ad_until;
    var thumb = card.photo ? '<span class="ar-admin-thumb' + (cover ? ' is-cover' : '') +
      '" data-ph="l' + esc(card.no) + (card.photo_revision ? '?revision=' + esc(card.photo_revision) : '') + '" aria-hidden="true"></span>' : '';
    return '<article class="ar-admin-row"><div class="ar-admin-main">' + thumb +
      '<div class="ar-admin-copy"><div class="ar-admin-meta"><span>' + P.listingLink(card.no) + '</span>' +
        (price ? '<span>' + esc(price) + '</span>' : '') + '</div>' +
      '<h3>' + esc(card.title || 'Без названия') + '</h3>' +
      (tag ? '<p class="ar-admin-ad-state' + (card.ad_live ? ' is-live' : '') + '">' + esc(tag) + '</p>' : '') +
      '</div></div><div class="ar-admin-actions">' +
      '<button type="button" class="qbtn" data-admin-open="' + esc(card.no) + '">Открыть</button>' +
      (canMove ? '<button type="button" class="qbtn" data-find="move" data-list-move="1" data-no="' +
        esc(card.no) + '" data-section="' + target + '">' +
        (target === 'car_own' ? 'В доставку' : 'В аренду') + '</button>' : '') +
      '</div></article>';
  }
  function load(append){
    if (!host) return;
    var seq = ++request;
    var url = '/api/taxi/arenda/manage?section=' + section + '&q=' + encodeURIComponent(query);
    if (append && cursor) url += '&before=' + cursor;
    else {
      cursor = null;
      if (photoObserver) photoObserver.disconnect();
      list.innerHTML = '';
      ArCampaigns.render(campaigns, [], section === 'ads');
    }
    var title = section === 'live_ads' ? 'Активная реклама' :
      section === 'all' ? 'Результаты поиска' : section === 'ending_ads' ? 'Реклама заканчивается' : filters[section];
    host.querySelector('.ar-admin-list-title').textContent = title;
    host.querySelector('.ar-admin-home').hidden = section === 'live_ads';
    host.querySelector('.ar-admin-result').textContent = 'Загрузка…';
    nextButton.hidden = true;
    return P.api(url).then(function(data){
      if (seq !== request) return;
      if (!append) ArCampaigns.render(campaigns, data.campaigns || [], section === 'ads');
      buttons.forEach(function(btn){
        var key = btn.dataset.adminFilter;
        btn.textContent = filters[key] + ' ' + data.counts[key];
      });
      if (data.items.length) {
        list.insertAdjacentHTML('beforeend', data.items.map(row).join(''));
        list.querySelectorAll('[data-ph]:not(.ok):not(.bad)').forEach(function(el){
          if (photoObserver) photoObserver.observe(el);
          else loadPhoto(el);
        });
      }
      host.querySelector('.ar-admin-result').textContent = (data.items.length || (data.campaigns || []).length) ? '' : (append ? 'Больше карточек нет' : section === 'live_ads' ?
        'Сейчас активных размещений нет' : 'Карточек нет');
      cursor = data.next;
      nextButton.hidden = !cursor;
    }).catch(function(err){
      if (seq !== request) return;
      host.querySelector('.ar-admin-result').textContent = err.message || 'Не удалось загрузить список';
      nextButton.hidden = !(append && cursor);
    });
  }
  function choose(key){
    section = key;
    buttons.forEach(function(btn){
      var on = btn.dataset.adminFilter === key;
      btn.classList.toggle('is-on', on);
      btn.setAttribute('aria-pressed', on);
    });
    return load(false);
  }
  function open(no){
    if (!detail) return Promise.resolve();
    if (document.activeElement && document.activeElement.matches('input')) document.activeElement.blur();
    detail.hidden = false;
    detail.scrollIntoView({block:'start'});
    return ArFind.find(no);
  }
  function mount(node, photoLoader){
    host = node;
    loadPhoto = photoLoader;
    if ('IntersectionObserver' in window) {
      photoObserver = new IntersectionObserver(function(entries){
        entries.forEach(function(entry){
          if (!entry.isIntersecting) return;
          photoObserver.unobserve(entry.target);
          loadPhoto(entry.target);
        });
      }, {rootMargin:'160px'});
    }
    host.innerHTML = '<div class="qcard ar-admin-tools">' +
      '<h2>Объявления</h2><form class="add-row ar-admin-search"><label for="arAdminQuery" class="sr-only">Название или номер</label>' +
      '<input id="arAdminQuery" type="search" maxlength="80" placeholder="Название или №" autocomplete="off">' +
      '<button type="submit" class="qbtn primary">Найти</button></form><div class="ar-admin-filters" aria-label="Раздел объявлений">' +
      Object.keys(filters).map(function(key){
        return '<button type="button" class="qbtn" data-admin-filter="' + key + '" aria-pressed="false">' + filters[key] + '</button>';
      }).join('') + '</div></div>' +
      '<div class="ar-admin-detail" hidden><button type="button" class="qbtn ar-admin-close">Закрыть карточку</button>' +
      ArFind.html() + '</div><div class="ar-admin-list-head"><h2 class="ar-admin-list-title"></h2>' +
      '<button type="button" class="qbtn ar-admin-home" hidden>На главную</button></div>' +
      '<div class="ar-campaigns" hidden></div><p class="ar-admin-result" role="status"></p><div class="ar-admin-list"></div>' +
      '<button type="button" class="qbtn ar-admin-next" hidden>Ещё объявления</button>';
    list = host.querySelector('.ar-admin-list');
    campaigns = host.querySelector('.ar-campaigns');
    detail = host.querySelector('.ar-admin-detail');
    input = host.querySelector('#arAdminQuery');
    buttons = Array.from(host.querySelectorAll('[data-admin-filter]'));
    nextButton = host.querySelector('.ar-admin-next');
    host.querySelector('form').addEventListener('submit', function(e){
      e.preventDefault();
      var value = input.value.trim();
      input.blur();
      if (/^№?\s*\d+$/.test(value)) { open(value.replace(/\D/g, '')); return; }
      detail.hidden = true;
      query = value;
      choose(value ? 'all' : 'live_ads');
    });
    input.addEventListener('search', function(){
      if (!input.value && query) { detail.hidden = true; query = ''; choose('live_ads'); }
    });
    node.addEventListener('click', function(e){
      var b = e.target.closest('button');
      if (!b) return;
      ArCampaigns.click(b);
      if (b.dataset.adminFilter || b.classList.contains('ar-admin-home')) {
        query = ''; input.value = ''; detail.hidden = true;
        choose(b.dataset.adminFilter || 'live_ads');
      }
      if (b.dataset.adminOpen) open(b.dataset.adminOpen);
      if (b === nextButton && cursor) load(true);
      if (b.classList.contains('ar-admin-close')) { detail.hidden = true; input.focus(); }
    });
    return choose(section);
  }
  function show(key){
    query = ''; input.value = ''; detail.hidden = true;
    return choose(key);
  }
  return { mount:mount, open:open, show:show, adLabel:adLabel, refresh:function(){ return load(false); } };
})();
