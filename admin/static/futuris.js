/* изменено 2026-10-21 14:30 */
/* ============================================================
   Пульт Футуриса (БЦ, демо @Futuris_by_bot): кто заходил, заявки, события. Только чтение.
   API — /api/futuris (admin/app.py → admin/futuris_db.py → ~/futuris-demo/data/futuris.db).
   ============================================================ */
(function(){
  var P = Pult, $ = P.$, esc = P.esc;
  var ROLES = { admin: 'администратор', tenant: 'арендатор', tech: 'техник', driver: 'водитель' };
  var KINDS = { service: 'Услуга', ride: 'Поездка', pass: 'Пропуск' };
  var STATUS = { new: 'новая', work: 'в работе', done: 'выполнена', cancel: 'отменена' };

  function msk(t){ return t ? String(t).replace(' ', 'T') + '+03:00' : ''; }   // futuris.db пишет минское время без пояса

  function person(u){
    var who = esc(u.name || '—') + (u.username ? ' <span class="m">@' + esc(u.username) + '</span>' : '');
    var meta = [ROLES[u.role] || u.role];
    if (u.company) meta.push(u.company);
    if (u.floor) meta.push(u.floor + ' эт.' + (u.office ? ', оф. ' + u.office : ''));
    return '<div class="qcard"><div class="qtop"><div class="qtitle">' + who + '</div></div>' +
      '<div class="qmeta"><span class="m">первый: ' + esc(P.fmtWhen(msk(u.first_visit))) + '</span>' +
      '<span class="m">последний: ' + esc(P.fmtWhen(msk(u.last_visit))) + '</span>' +
      '<span class="m">заходов: ' + u.visits + '</span></div>' +
      '<div class="qmeta">' + meta.map(function(t){ return '<span class="m">' + esc(t) + '</span>'; }).join('') + '</div></div>';
  }

  function brief(b){
    return '<div class="qcard"><div class="qtop"><div class="qtitle">ТЗ №' + b.id + ' · ' + esc(b.author_name || '—') + '</div></div>' +
      '<div class="qmeta"><span class="m">' + P.icon('clock') + esc(P.fmtWhen(msk(b.created))) + '</span><span class="m">' + esc(b.src) + '</span></div>' +
      (b.structured ? '<div class="qdetail" style="display:block;white-space:pre-wrap">' + esc(b.structured) + '</div>' : '<div class="qreason">разбираю по пунктам…</div>') +
      '<button class="qtoggle" type="button" data-toggle aria-expanded="false">Как сказал заказчик</button><div class="qdetail">' + esc(b.raw) + '</div></div>';
  }

  function ticket(t){
    var title = t.title || KINDS[t.kind] || t.kind;
    var meta = [KINDS[t.kind] || t.kind, STATUS[t.status] || t.status];
    if (t.author_name) meta.push(t.author_name);
    if (t.worker_name) meta.push('исполнитель: ' + t.worker_name);
    return '<div class="qcard' + (t.urgent ? ' is-failed' : '') + '"><div class="qtop"><div class="qtitle">' +
      (t.urgent ? '🔥 ' : '') + esc(title) + '</div></div>' +
      '<div class="qmeta"><span class="m">' + P.icon('clock') + esc(P.fmtWhen(msk(t.created))) + '</span>' +
      meta.map(function(x){ return '<span class="m">' + esc(x) + '</span>'; }).join('') +
      (t.demo ? '<span class="tag">демо</span>' : '') + '</div></div>';
  }

  function render(d){
    var s = d.stats;
    $('stLive').textContent = s.live; $('stOpen').textContent = s.open; $('stTotal').textContent = s.tickets;
    $('statusLine').textContent = 'Демо-персонажей: ' + s.demo + ' · обновлено ' + P.fmtTime(new Date().toISOString());
    $('peopleCount').textContent = d.people.length ? d.people.length : '';
    $('people').innerHTML = d.people.length ? d.people.map(person).join('') : '<div class="empty">Живых людей пока нет</div>';
    $('briefsCount').textContent = d.briefs.length ? d.briefs.length : '';
    $('briefs').innerHTML = d.briefs.length ? d.briefs.map(brief).join('') : '<div class="empty">Заказчик пока ничего не присылал</div>';
    $('ticketsCount').textContent = d.tickets.length ? d.tickets.length : '';
    $('tickets').innerHTML = d.tickets.length ? d.tickets.map(ticket).join('') : '<div class="empty">Заявок пока нет</div>';
    $('events').innerHTML = d.events.length ? d.events.map(function(e){
      return '<div class="qcard"><div class="qtitle">' + esc(e.text) + '</div><div class="qmeta"><span class="m">' +
        P.icon('clock') + esc(P.fmtWhen(msk(e.at))) + '</span><span class="m">заявка №' + e.ticket + '</span></div></div>';
    }).join('') : '<div class="empty">Событий пока нет</div>';
  }

  function load(){
    P.api('/api/futuris').then(render).catch(function(e){ $('statusLine').textContent = e.message; $('statusLine').classList.add('warn'); });
  }

  P.boot({ back: true, onReady: function(){
    load();
    document.addEventListener('click', function(e){
      var b = e.target.closest('[data-toggle]'); if (!b) return;
      var d = b.nextElementSibling, open = !d.classList.contains('open');
      d.classList.toggle('open', open); b.textContent = open ? 'Скрыть' : 'Как сказал заказчик';
    });
    $('liveTile').addEventListener('click', function(){
      var b = $('peopleBlock'), open = b.hidden;
      b.hidden = !open; this.setAttribute('aria-expanded', String(open));
      if (open) b.scrollIntoView({ behavior: 'smooth', block: 'start' });
    });
    document.addEventListener('visibilitychange', function(){ if (!document.hidden) load(); });
  } });
})();
