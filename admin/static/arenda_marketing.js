/* изменено 2026-11-26 19:39 */
var ArMarketing = (function(P){
  var pane, period = 'week', version = 0, requestId;
  var esc = P.esc;
  var endpoint = '/api/taxi/marketing';
  var periods = {day:'День', week:'Неделя', month:'Месяц', all:'Весь период'};
  var amounts = new Intl.NumberFormat('ru-RU', {maximumFractionDigits:2});

  function amount(n, unit){ return n == null ? '—' : amounts.format(n) + (unit || ' р.'); }
  function stat(label, value){ return '<div><dt>' + label + '</dt><dd>' + esc(value) + '</dd></div>'; }
  function link(label, value){
    return '<div class="mk-link"><label>' + label + '<input readonly value="' + esc(value) + '"></label>' +
      '<button type="button" class="qbtn" data-copy aria-label="Копировать ссылку: ' + label + '">Копировать</button></div>';
  }

  function sourceColor(key, index){
    if (key === 'direct' || key === 'legacy') return 'gray';
    if (key === 'website' || /сайт/.test(key)) return 'gold';
    if (/instagram|инстаграм/.test(key)) return 'pink';
    if (/telegram ads|телеграм ads/.test(key)) return 'blue';
    if (/telegram|телеграм/.test(key)) return 'violet';
    return ['blue', 'pink', 'violet', 'gold'][index % 4];
  }

  function overview(data){
    var peak = data.sources.length ? data.sources[0].users : 1;
    var bars = data.sources.map(function(source, index){
      var width = 100 * source.users / peak;
      return '<li><div class="mk-source-label"><span>' + esc(source.title) + '</span><strong>' + amounts.format(source.users) +
        '</strong></div><div class="mk-track" aria-hidden="true"><span class="mk-fill ' + sourceColor(source.key, index) +
        '" style="width:' + width + '%"></span></div></li>';
    }).join('');
    return '<dl class="mk-overview-grid">' +
      stat('Новые пользователи', amounts.format(data.new_users)) +
      stat('Бюджет рекламы', amount(data.budget, ' BYN')) +
      stat('Пришли с рекламы', amounts.format(data.paid_users)) +
      stat('Стоимость привлечения', amount(data.cpa, ' BYN')) + '</dl>' +
      '<p class="mk-overview-note">Бюджет и стоимость — за всё время. Реклама — кампании с бюджетом больше нуля.</p>' +
      '<div class="mk-source-chart"><h3>Источники пользователей</h3>' +
      (bars ? '<ul class="mk-source-list">' + bars + '</ul>' : '<p class="mk-note">За этот период новых пользователей нет.</p>') + '</div>';
  }

  function card(c, open){
    var id = Number(c.id);
    return '<details class="card mk-card" data-campaign="' + id + '"' + (open ? ' open' : '') + '>' +
      '<summary class="mk-card-toggle"><span><strong>' + esc(c.title) + '</strong><span class="mk-note">' + esc(c.source) + '</span></span>' +
      '<svg viewBox="0 0 24 24" width="20" height="20" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m6 9 6 6 6-6"/></svg></summary>' +
      '<dl class="mk-stats">' + stat('Новые за период', c.new_users) + stat('Ранее привлечённые по ссылке', c.existing_users) +
      stat('Активные в приложении', c.active_users) + stat('Вернулись в другой день', c.returned_users) +
      stat('Входы в бот и приложение по метке', c.tagged_visits) + stat('Открытия приложения', c.app_opens) +
      stat('Переходы в канал', c.channel_clicks) + stat('Подписки по ссылке', c.channel_joins) +
      stat('Свайпы', c.swipes) + stat('Новые за всё время', c.total_new) +
      stat('Бюджет за всё время', amount(c.budget)) + stat('Цена нового за всё время', amount(c.cpa)) + '</dl>' +
      '<h3 class="mk-card-heading">Ссылки и бюджет</h3><div class="mk-links">' +
        link('Бот BY Taxi', c.bot_link) + (c.channel_ready ? link('Канал «Такси РБ · BY Taxi»', c.channel_link) : '<p>Готовим ссылку на канал…</p>') + '</div>' +
        '<form class="mk-budget" data-budget="' + id + '"><label>Бюджет, BYN<input name="budget" type="number" inputmode="decimal" min="0" max="9999999999.99" step="0.01" required value="' + esc(c.budget) + '"></label>' +
        '<button class="qbtn primary" type="submit">Сохранить</button><p class="mk-error" role="alert"></p></form></details>';
  }

  async function load(openId){
    var current = ++version, list = pane.querySelector('.mk-list'), summary = pane.querySelector('.mk-overview-data');
    pane.querySelectorAll('[data-period]').forEach(function(b){
      b.classList.toggle('is-on', b.dataset.period === period);
      b.setAttribute('aria-pressed', String(b.dataset.period === period));
    });
    summary.setAttribute('aria-busy','true');
    list.setAttribute('aria-busy','true');
    try {
      var data = await P.api(endpoint + '?period=' + period);
      if (current !== version) return;
      summary.innerHTML = overview(data.summary);
      var open = new Set(Array.from(list.querySelectorAll('[data-campaign][open]'), function(c){ return c.dataset.campaign; }));
      list.innerHTML = data.campaigns.length ? data.campaigns.map(function(c){
        return card(c, open.has(String(c.id)) || c.id === openId);
      }).join('') : '<p class="mk-note">Создайте кампанию, чтобы получить рекламные ссылки.</p>';
      if (data.campaigns.some(function(c){ return !c.channel_ready; })) {
        setTimeout(function(){ if (current === version && pane.isConnected) load(); }, 15000);
      }
    } catch (e) {
      if (current === version) {
        list.textContent = '';
        summary.textContent = 'Не удалось загрузить статистику. ';
        var retry = document.createElement('button');
        retry.type = 'button'; retry.className = 'qbtn'; retry.textContent = 'Повторить';
        retry.addEventListener('click', load); summary.append(retry);
      }
    } finally {
      if (current === version) {
        summary.setAttribute('aria-busy','false');
        list.setAttribute('aria-busy','false');
      }
    }
  }

  async function submit(e){
    var form = e.target;
    if (!form.matches('.mk-form, .mk-budget')) return;
    e.preventDefault();
    var button = form.querySelector('button[type=submit]'), error = form.querySelector('.mk-error');
    if (button.disabled) return;
    error.textContent = ''; button.disabled = true;
    var data = new FormData(form), body = { budget: data.get('budget') }, openId;
    try {
      if (form.dataset.budget) {
        await P.api(endpoint + '/' + form.dataset.budget + '/budget', body, 'PUT');
      } else {
        if (!requestId) requestId = Array.from(crypto.getRandomValues(new Uint8Array(16)), function(b){ return b.toString(16).padStart(2, "0"); }).join("");
        body.title = data.get('title'); body.source = data.get('source'); body.request_id = requestId;
        var created = await P.api(endpoint, body);
        openId = created.id;
        requestId = null; form.reset(); form.closest('details').open = false;
      }
      P.haptic('success');
      await load(openId);
    } catch (err) {
      error.textContent = err.message || 'Не удалось сохранить';
    } finally {
      button.disabled = false;
    }
  }

  async function click(e){
    var button = e.target.closest('button');
    if (!button) return;
    if (button.dataset.period && button.dataset.period !== period) {
      period = button.dataset.period;
      P.haptic('select'); load();
    } else if (button.hasAttribute('data-copy')) {
      var field = button.closest('.mk-link').querySelector('input');
      try {
        await navigator.clipboard.writeText(field.value);
        button.textContent = 'Скопировано';
      } catch (_) {
        field.focus(); field.select();
        if (document.execCommand('copy')) button.textContent = 'Скопировано';
      }
    }
  }

  function show(element){
    if (!pane) {
      pane = element;
      pane.innerHTML = '<section class="card mk-overview" aria-labelledby="mk-title"><h2 id="mk-title">Маркетинг BY Taxi</h2>' +
        '<div class="seg mk-period" role="group" aria-label="Период по Минску">' + Object.keys(periods).map(function(key){
          return '<button type="button" data-period="' + key + '" aria-pressed="false">' + periods[key] + '</button>';
        }).join('') + '</div><div class="mk-overview-data" aria-live="polite"><p class="mk-note">Загружаем статистику…</p></div></section>' +
        '<h2 class="mk-campaigns-title">Кампании</h2><details class="card mk-create"><summary>Новая кампания</summary><form class="mk-form">' +
        '<label>Название<input name="title" maxlength="100" required></label>' +
        '<label>Источник<input name="source" maxlength="60" placeholder="Например, Instagram" required></label>' +
        '<label>Бюджет, BYN<input name="budget" type="number" inputmode="decimal" min="0" max="9999999999.99" step="0.01" value="0" required></label>' +
        '<button type="submit" class="qbtn primary">Создать кампанию</button><p class="mk-error" role="alert"></p></form></details>' +
        '<div class="mk-list" aria-live="polite"><p class="mk-note">Загружаем кампании…</p></div>';
      pane.addEventListener('submit', submit);
      pane.addEventListener('click', click);
    }
    load();
  }

  return {show:show};
})(Pult);
