/* изменено 2026-11-01 16:39 */
/* Пульт → Аренда → «Жалобы»: на какие объявления пожаловались в @BY_Taxi_Bot (arenda-bot server/reports.py).
   Две жалобы от разных людей скрывают карточку («скрыта») — здесь решение: вернуть в ленту или убрать. Одна жалоба — карточка ещё в ленте. */
window.ArReports = (function(){
  var P = Pult, esc = P.esc;
  var WHY = { scam: 'похоже на обман', gone: 'не актуально', wrong: 'неверные данные', other: 'другое' };
  function html(d){
    var list = d.reports || []; if (!list.length) return '';
    var held = list.filter(function(r){ return r.held; }).length;
    var cards = list.map(function(r){
      return '<div class="qcard ar-mod"><div class="ar-rep-top"><span class="qtime">' + esc(P.fmtWhen(r.at)) + '</span>' +
          '<span class="ar-lead-kind' + (r.held ? ' held' : '') + '">' + (r.held ? 'скрыта' : 'в ленте') + '</span></div>' +
        '<div class="ar-rep-title">' + P.listingLink(r.no) + ' ' + esc(r.title) + '</div>' +
        '<div class="ar-lead-for">жалоб: ' + r.n + ' · ' + (r.reasons || []).map(function(x){ return esc(WHY[x] || x); }).join(', ') + '</div>' +
        '<div class="ar-lead-msg ar-rep-where">' + esc(r.phone || 'без телефона') + '<br>' + esc(r.where) + '</div>' +
        '<div class="qactions"><button class="qbtn ok" type="button" data-rep="restore" data-no="' + r.no + '">' + (r.held ? 'Вернуть' : 'Оставить') + '</button>' +
          '<button class="qbtn danger" type="button" data-rep="remove" data-no="' + r.no + '">' + (r.held ? 'Убрать насовсем' : 'Скрыть') + '</button></div></div>';
    }).join('');
    return ArFold.html('rep', 'Жалобы', list.length + (held ? ' · скрыто ' + held : ''),
      '<p class="section-hint">Две жалобы от разных людей скрывают объявление до твоего решения.</p>' + cards);
  }
  function click(b, reload){
    if (!b.dataset.rep) return false;
    var ok = b.dataset.rep === 'restore';
    P.confirmAsync(ok ? 'Оставить объявление в ленте? Жалобы по нему закроются.' : 'Убрать объявление из ленты?').then(function(yes){
      if (!yes) return;
      P.busy(b, true);
      P.api('/api/taxi/arenda/report', { no: +b.dataset.no, action: b.dataset.rep })
        .then(function(){ P.toast(ok ? 'Объявление в ленте' : 'Убрано из ленты'); return reload(); })
        .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
    });
    return true;
  }
  return { html: html, click: click };
})();
