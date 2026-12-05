/* изменено 2026-10-13 12:40 */
/* Пульт → Аренда → «Номера»: кто подтвердил номера в @BY_Taxi_Bot (arenda-bot server/owners.py).
   Звонок с кодом: человеку показали код и номер владельца — позвонили, назвали код → «Разрешить» (номер закрепит бот).
   Ниже — номера с людьми (как получили доступ) и «Убрать», цифры: вопросы владельцам, скрытые, переписки. */
window.ArOwners = (function(){
  var P = Pult, esc = P.esc;
  var VIA = { telegram: 'через Telegram', call: 'по звонку', invite: 'по приглашению', helper: 'помощник' };
  function tel(p){ var d = String(p || '').replace(/\D/g, ''); return d.length === 12 ? '+' + d.slice(0, 3) + ' ' + d.slice(3, 5) + ' ' + d.slice(5, 8) + '-' + d.slice(8, 10) + '-' + d.slice(10) : p; }
  function who(x){ return esc(x.name || x.who || 'Без имени') + (x.username ? ' · @' + esc(x.username) : '') + ' · ID ' + x.tg_id; }

  // inBox — внутри сворачиваемого блока в «Контактах» (13.10): без своего заголовка, его заменяет строка блока
  function html(d, inBox){
    var o = d.owners; if (!o) return '';
    var s = o.stats, claims = o.claims || [], phones = o.phones || [];
    var cards = claims.map(function(c){
      return '<div class="qcard ar-mod ar-own-claim"><div class="qtop"><span class="qtime">' + esc(P.fmtWhen(c.at)) + '</span>' +
          '<div class="qtitle"><span class="nw">' + esc(tel(c.phone)) + '</span></div><span class="ar-lead-kind">звонок с кодом</span></div>' +
        '<div class="ar-own-code">код <b>' + esc(c.code) + '</b></div>' +
        '<div class="ar-lead-for">' + who(c) + ' · объявлений с номером: ' + c.n + '</div>' +
        '<div class="ar-lead-msg">Должны позвонить с этого номера и назвать код.</div>' +
        '<div class="qactions"><button class="qbtn ok" type="button" data-claim="approve" data-id="' + c.id + '">Разрешить</button>' +
          '<button class="qbtn danger" type="button" data-claim="reject" data-id="' + c.id + '">Отказать</button></div></div>';
    }).join('');
    var rows = phones.map(function(p){
      return '<div class="ar-own-phone"><div class="ar-own-ph"><span class="nw">' + esc(tel(p.phone)) + '</span><small>' + p.n + ' в ленте</small></div>' +
        p.people.map(function(x, i){
          return '<div class="ch-row ar-src"><span class="ar-dot ' + (x.via === 'helper' ? 'idle' : '') + '" aria-hidden="true"></span>' +
            '<span class="ch-name">' + who(x) + '<span class="ch-title">' + (i === 0 && x.via !== 'helper' ? 'главный · ' : '') + VIA[x.via] + ' · ' + esc(P.fmtWhen(x.at)) + '</span></span>' +
            '<button class="qbtn danger" type="button" data-revoke="' + esc(p.phone) + '" data-uid="' + x.tg_id + '">Убрать</button></div>';
        }).join('') + '</div>';
    }).join('');
    return (inBox ? '' : '<h2 class="section-title">Номера <span class="count">' + phones.length + ' подтверждено' + (claims.length ? ' · ' + claims.length + ' ждут звонка' : '') + '</span></h2>') +
      '<p class="section-hint">Владельцы подтверждают номер в боте и сами меняют цены и скрывают объявления. Если номер не тот, что в Telegram, — звонят тебе и называют код.</p>' +
      cards +
      '<div class="stat-grid">' +
        '<div class="stat-tile"><div class="stat-value">' + s.answered + '/' + s.asked + '</div><div class="stat-label">ответили на «показывать?»</div></div>' +
        '<div class="stat-tile"><div class="stat-value">' + s.hidden + '</div><div class="stat-label">скрыли владельцы</div></div>' +
        '<div class="stat-tile"><div class="stat-value">' + s.chats + '</div><div class="stat-label">переписок' + (s.chats7 ? ', +' + s.chats7 + ' за 7 дн' : '') + '</div></div></div>' +
      (s.strict ? '<p class="section-hint" style="margin-top:8px">Пытались взять чужой номер: <b>' + s.strict + '</b> — им любой номер только с подтверждением.</p>' : '') +
      (rows ? '<div class="card" style="margin-top:10px">' + rows + '</div>' : '');
  }

  // true — клик обработан
  function click(b, reload){
    if (b.dataset.claim) {
      var ok = b.dataset.claim === 'approve';
      P.confirmAsync(ok ? 'Позвонили с этого номера и назвали код? Номер закрепится, человеку придёт сообщение.' : 'Отказать? Человеку придёт сообщение, что номер не подтверждён.')
        .then(function(yes){
          if (!yes) return;
          P.busy(b, true);
          P.api('/api/taxi/arenda/claim', { id: +b.dataset.id, action: b.dataset.claim })
            .then(function(){ P.toast(ok ? 'Разрешено — бот закрепит номер в течение минуты' : 'Отказано'); return reload(); })
            .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
        });
      return true;
    }
    if (b.dataset.revoke) {
      P.confirmAsync('Убрать доступ к объявлениям номера ' + tel(b.dataset.revoke) + '?').then(function(yes){
        if (!yes) return;
        P.busy(b, true);
        P.api('/api/taxi/arenda/access/revoke', { phone: b.dataset.revoke, tg_id: +b.dataset.uid })
          .then(function(){ P.toast('Доступ убран'); return reload(); })
          .catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
      });
      return true;
    }
    return false;
  }
  return { html: html, click: click };
})();
