/* изменено 2026-10-08 15:10 */
/* Пульт → Аренда → «Приглашённые владельцы»: номера, которые люди вводят на экране ожидания до открытия (arenda-bot server/prelaunch.py).
   «Подтвердить» — бот закрепит номер за человеком и напишет ему; блок с телефоном получает зелёную обводку. «Отклонить» — бот сообщит об отказе. */
window.ArInvites = (function(){
  var P = Pult, esc = P.esc;
  function tel(p){ var d = String(p || '').replace(/\D/g, ''); return d.length === 12 ? '+' + d.slice(0, 3) + ' ' + d.slice(3, 5) + ' ' + d.slice(5, 8) + '-' + d.slice(8, 10) + '-' + d.slice(10) : p; }
  var ST = { pending: 'ждёт решения', approved: 'подтверждён', rejected: 'отклонён' };
  var HOW = { auto: 'Подтверждён автоматически — номер прислан через Telegram', taken: 'Номер уже подтверждён другим человеком — реши, кому он принадлежит' };
  function html(d){
    var list = d.invites || []; if (!list.length && !d.remind_n) return '';
    var wait = list.filter(function(x){ return x.status === 'pending'; }).length, ok = list.filter(function(x){ return x.status === 'approved'; }).length;
    var cards = list.map(function(x){
      return '<div class="qcard ar-inv ' + x.status + '"><div class="ar-rep-top"><span class="qtime">' + esc(P.fmtWhen(x.at)) + '</span>' +
          '<span class="ar-lead-kind inv-' + x.status + '">' + ST[x.status] + '</span></div>' +
        '<div class="ar-inv-phone"><span class="nw">' + esc(tel(x.phone)) + '</span></div>' +
        (HOW[x.how] ? '<div class="ar-lead-msg">' + esc(HOW[x.how]) + '</div>' : '') +
        '<div class="ar-lead-for">' + esc(x.who || 'Без имени') + (x.username ? ' · @' + esc(x.username) : '') + ' · ID ' + x.tg_id + '</div>' +
        '<div class="ar-lead-msg">' + (x.n ? 'Объявлений с номером: ' + x.n + (x.sample ? ' — ' + esc(x.sample) : '') : 'Объявлений с этим номером в ленте нет') + '</div>' +
        (x.status === 'pending'
          ? '<div class="qactions"><button class="qbtn ok" type="button" data-inv="approve" data-id="' + x.id + '">Подтвердить</button>' +
            '<button class="qbtn danger" type="button" data-inv="reject" data-id="' + x.id + '">Отклонить</button></div>' : '') +
      '</div>';
    }).join('');
    return '<h2 class="section-title">Приглашённые владельцы <span class="count">' + (wait ? wait + ' ждут · ' : '') + ok + ' подтв.</span></h2>' +
      '<p class="section-hint">Номера с экрана с таймером. «Поделиться номером» подтверждается автоматически, введённый вручную — после твоего решения: подтверждай только тех, кого сам пригласил.' + (d.remind_n ? ' Нажали «Напомнить об открытии»: ' + d.remind_n + '.' : '') + '</p>' + cards;
  }
  function click(b, reload){
    if (!b.dataset.inv) return false;
    var ok = b.dataset.inv === 'approve';
    P.confirmAsync(ok ? 'Ты приглашал этого человека? Номер закрепится за ним, бот напишет ему.' : 'Отклонить? Человеку придёт сообщение, что номер не подтверждён.').then(function(yes){
      if (!yes) return;
      P.busy(b, true);
      P.api('/api/taxi/arenda/invite', { id: +b.dataset.id, action: b.dataset.inv })
        .then(function(){ P.toast(ok ? 'Подтверждено — бот закрепит номер и напишет человеку' : 'Отклонено'); return reload(); })
        .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
    });
    return true;
  }
  return { html: html, click: click };
})();
