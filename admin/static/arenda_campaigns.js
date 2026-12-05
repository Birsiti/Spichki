/* изменено 2026-11-25 21:52 */
window.ArCampaigns = (function(){
  var P = Pult, esc = P.esc, root, groups = [], busy = false;
  function numbers(group){
    return group.cards.map(function(c){ return c.no; });
  }
  function summary(group){
    var dates = Array.from(new Set(group.cards.map(function(c){ return c.ad_until || ''; })));
    if (dates.length > 1) return 'Разные сроки';
    if (!dates[0]) return 'Срок не назначен';
    return ArManage.adLabel(group.cards.find(function(c){ return c.ad_live; }) || group.cards[0]);
  }
  function card(group){
    var count = group.cards.length, id = esc(group.id);
    return '<details class="ar-campaign"><summary><strong>' + esc(group.title) + '</strong><span>' +
      esc(count) + ' карт. · ' + esc(summary(group)) + '</span>' +
      '<span>За 7 дней: ' + esc(group.views) + ' показов · ' + esc(group.clicks) + ' нажатий</span></summary>' +
      '<div class="ar-campaign-body"><ul>' +
      group.cards.map(function(c){
        return '<li><div class="ar-campaign-card"><div><span>' + P.listingLink(c.no) + ' · ' + esc(c.title || 'Карточка недоступна') + '</span><small>' +
          esc(ArManage.adLabel(c) || 'Срок не назначен') + '</small></div><button type="button" class="qbtn" data-admin-open="' + esc(c.no) + '">Редактировать</button></div></li>';
      }).join('') + '</ul>' +
      '<label for="arCampaignDate' + id + '">Последний день показа</label><div class="ar-admin-actions">' +
      '<input id="arCampaignDate' + id + '" type="date"><button type="button" class="qbtn primary" data-campaign-extend="' + id + '">Продлить все</button>' +
      '<button type="button" class="qbtn" data-campaign-edit="' + id + '">Изменить состав</button></div></div></details>';
  }
  function form(group){
    var panel = root.querySelector('.ar-campaign-form');
    panel.hidden = false;
    panel.elements.title.value = group ? group.title : '';
    panel.elements.numbers.value = group ? numbers(group).join(', ') : '';
    panel.elements.id.value = group ? group.id : '';
    panel.elements.title.focus();
  }
  function render(node, data, ads){
    root = node;
    groups = data || [];
    root.hidden = !groups.length && !ads;
    root.innerHTML = root.hidden ? '' : '<div class="ar-admin-list-head"><h2 class="ar-admin-list-title">Кампании</h2>' +
      (ads ? '<button type="button" class="qbtn" data-campaign-new>Создать кампанию</button>' : '') + '</div>' +
      '<form class="qcard ar-campaign-form" hidden><input name="id" type="hidden">' +
      '<label>Название<input name="title" required maxlength="80"></label>' +
      '<label>Номера карточек<textarea name="numbers" rows="2" required placeholder="Например, 18456, 18463"></textarea></label>' +
      '<div class="ar-admin-actions"><button type="submit" class="qbtn primary">Сохранить</button>' +
      '<button type="button" class="qbtn" data-campaign-cancel>Отмена</button></div></form>' + groups.map(card).join('');
    var editForm = root.querySelector('form');
    if (editForm) editForm.addEventListener('submit', function(e){
      e.preventDefault();
      var raw = editForm.elements.numbers.value.trim().split(/[\s,;№]+/).filter(Boolean);
      if (!raw.length || !raw.every(function(x){ return /^\d+$/.test(x); })) {
        P.toast('Укажите номера карточек через запятую или пробел', true); return;
      }
      send('/api/taxi/arenda/campaigns', {
        id: +editForm.elements.id.value || null, title:editForm.elements.title.value, numbers:raw.map(Number)
      }, editForm.querySelector('button[type=submit]'), 'Кампания сохранена');
    });
  }
  function send(url, data, button, success){
    if (busy) return;
    busy = true;
    P.busy(button, true);
    return P.api(url, data).then(function(){ P.toast(success); return ArManage.refresh(); })
      .catch(function(e){ P.toast(e.message, true); })
      .finally(function(){ busy = false; P.busy(button, false); });
  }
  function click(b){
    if (!root || !root.contains(b)) return;
    if (b.hasAttribute('data-campaign-new')) { form(null); return; }
    if (b.hasAttribute('data-campaign-cancel')) { root.querySelector('form').hidden = true; return; }
    var id = +(b.dataset.campaignEdit || b.dataset.campaignExtend);
    var group = groups.find(function(g){ return g.id === id; });
    if (!group) return;
    if (b.dataset.campaignEdit) { form(group); return; }
    if (busy) return;
    var field = root.querySelector('#arCampaignDate' + id), day = field.value;
    if (!day) { P.toast('Выберите последний день показа', true); field.focus(); return; }
    busy = true;
    P.confirmAsync('Продлить «' + group.title + '» для ' + group.cards.length +
      ' карточек по ' + day.split('-').reverse().join('.') + ' включительно?')
      .then(function(yes){
        busy = false;
        if (yes) return send('/api/taxi/arenda/campaigns/extend',
          {id:id,last_day:day,numbers:numbers(group)}, b, 'Срок кампании продлён');
      }).catch(function(e){ busy = false; P.toast(e.message, true); });
  }
  return {render:render, click:click};
})();
