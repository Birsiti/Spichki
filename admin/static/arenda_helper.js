/* изменено 2026-11-02 21:16 */
/* Пульт → Аренда → «Помощник»: диалоги GPT-помощника в чате с @BY_Taxi_Bot (arenda-bot server/helper.py) по людям.
   «Поправить» — владелец пишет, как надо отвечать; поправка уходит в запрос модели (arenda.helper_rules). Ответы владельца людям тоже видны. */
/* Раскрывающаяся кнопка раздела (Помощник, Жалобы, На проверке): закрыта по умолчанию (open — открыть, пока не нажимали; 02.11: «На проверке» с новыми),
   состояние живёт между автообновлениями. */
window.ArFold = (function(){
  var st = {};
  return {
    html: function(key, label, count, inner, open){
      var on = key in st ? st[key] : !!open;
      return '<button class="qbtn" type="button" data-fold="' + key + '" aria-expanded="' + on + '" style="width:100%;min-height:48px;margin:14px 0 8px;display:flex;justify-content:space-between;align-items:center">' +
        '<span>' + label + (count ? ' · ' + count : '') + '</span><span class="ar-fold-arrow">' + (on ? '▴' : '▾') + '</span></button>' +
        '<div class="ar-fold-body"' + (on ? '' : ' hidden') + '>' + inner + '</div>';
    },
    click: function(b){
      var k = b.dataset.fold; if (!k) return false;
      st[k] = b.getAttribute('aria-expanded') !== 'true'; b.nextElementSibling.hidden = !st[k];
      b.setAttribute('aria-expanded', st[k]); b.querySelector('.ar-fold-arrow').textContent = st[k] ? '▴' : '▾'; return true;
    }
  };
})();
window.ArHelper = (function(){
  var P = Pult, esc = P.esc;
  var WHO = { user:'Клиент', assistant:'ИИ-помощник', admin:'Администратор', customer:'Клиент', helper:'ИИ-помощник', vps:'VPS · Codex', pult:'Вы · пульт', telegram_admin:'Вы · Telegram', publication:'Автоуведомление' };
  function source(m){return WHO[m.origin] || (m.role==='user'?'Клиент':m.purpose==='publication'?'Автоуведомление':m.role==='assistant'?'ИИ-помощник':'Администратор · источник неизвестен');}
  function category(m){return m.origin==='vps'?'vps':m.origin==='helper'||(m.role==='assistant'&&!m.purpose)?'helper':m.role==='admin'?'admin':m.purpose==='publication'?'publication':'customer';}
  var DELIVERY = {queued:'В очереди',sending:'Отправляется',sent:'Отправлено',failed:'Не отправлено',unknown:'Доставка не подтверждена'};
  var expanded = {}, drafts = {}, mode = 'all';
  function dialog(x){
    var title = esc(x.name || ('ID ' + x.tg_id)) + (x.verified ? ' <span style="color:#20aa85" aria-label="Контакт подтверждён">✓</span>' : '') + (x.username ? ' · @' + esc(x.username.replace(/^@/,'')) : '');
    var last = x.msgs.length ? x.msgs[x.msgs.length - 1].at : '';
    var lastMsg = x.msgs[x.msgs.length-1] || {}; lastMsg.role = lastMsg.role || 'user';
    var lastUser = x.msgs.filter(function(m){return m.role==='user';}).pop();
    var rows = x.msgs.map(function(m){
      var state = m.role==='user' ? '' : (DELIVERY[m.delivery] || 'Старая запись · доставка не проверялась');
      var tone={helper:'rgba(36,164,203,.12)',vps:'rgba(154,108,224,.15)',admin:'rgba(50,160,130,.14)',publication:'rgba(198,154,50,.12)',customer:'rgba(130,145,160,.12)'}[category(m)];
      return '<div class="ar-lead-msg" style="padding:12px;border-radius:12px;margin:8px 0;background:'+tone+'"><b>' + source(m) + '</b><span style="font-size:14px;opacity:.9"> · '+esc(P.fmtWhen(m.sent_at||m.at))+'</span><div style="white-space:pre-wrap;overflow-wrap:anywhere;margin-top:8px;font-size:16px;line-height:1.45">' + esc(m.text) + '</div>'+(state?'<div style="font-size:14px;margin-top:8px;opacity:.9">'+esc(state)+'</div>':'')+(m.role==='user'&&m.to_admin?'<div style="font-size:14px;margin-top:8px">Администратору</div>':'')+'</div>';
    }).join('');
    return '<div class="qcard ar-mod" data-hlp-uid="'+x.tg_id+'"><button type="button" class="qbtn" data-hlp="open" data-last="'+(lastUser?lastUser.id:0)+'" aria-expanded="'+!!expanded[x.tg_id]+'" style="width:100%;min-height:64px;text-align:left;display:flex;justify-content:space-between;align-items:center;gap:12px"><span style="min-width:0;overflow:hidden"><b>'+title+'</b><br><span style="font-weight:400;font-size:14px;opacity:.9;display:block;white-space:nowrap;overflow:hidden;text-overflow:ellipsis">'+esc(source(lastMsg)+': '+(lastMsg.text||''))+'</span></span><span style="flex-shrink:0;text-align:right;font-size:14px">'+esc(P.fmtWhen(last))+(x.unread?'<br><b style="color:#22a9e3">'+x.unread+' новых</b>':'')+'　'+(expanded[x.tg_id]?'▴':'▾')+'</span></button><div class="ar-hlp-thread"'+(expanded[x.tg_id]?'':' hidden')+'>'+rows+
      '<label style="display:block;margin-top:12px;font-size:14px">Ответить<textarea class="ar-hlp-reply" rows="3" maxlength="2000" style="box-sizing:border-box;width:100%;font:inherit;margin-top:6px" placeholder="Сообщение от BY Taxi">'+esc(drafts[x.tg_id]||'')+'</textarea></label><div class="qactions"><button class="qbtn ok" type="button" data-hlp="send">Отправить</button></div>'+
      '<div class="qactions"><button class="qbtn" type="button" data-hlp="fix">Поправить</button></div>' +
      '<div class="ar-hlp-form" hidden><textarea class="ar-hlp-text" rows="3" maxlength="600" style="width:100%;font:inherit" placeholder="Как надо отвечать в таких случаях"></textarea>' +
      '<div class="qactions"><button class="qbtn ok" type="button" data-hlp="save">Сохранить поправку</button></div></div></div></div>';
  }
  function html(d){
    var h = d.helper; if (!h || (!h.dialogs.length && !h.rules.length)) return '';
    var rules = h.rules.length ? '<div class="qcard ar-mod"><div class="ar-rep-title">Поправки помощника</div>' + h.rules.map(function(r){
      return '<div class="ar-lead-msg">' + esc(r.text) + ' <button class="qbtn danger" type="button" data-hlp="del" data-id="' + r.id + '">Снять</button></div>';
    }).join('') + '</div>' : '';
    var unread=h.dialogs.filter(function(x){return x.unread>0;}).length;
    var counts={all:h.dialogs.length,unread:unread,helper:0,vps:0,admin:0,publication:0};
    h.dialogs.forEach(function(x){['helper','vps','admin','publication'].forEach(function(k){counts[k]+=x.msgs.filter(function(m){return category(m)===k;}).length;});});
    var shown=h.dialogs.filter(function(x){return mode==='all'||(mode==='unread'?x.unread>0:x.msgs.some(function(m){return category(m)===mode;}));});
    var filters=[['all','Все'],['unread','Новые'],['helper','ИИ'],['vps','VPS'],['admin','Ваши'],['publication','Авто']].map(function(a){return '<button type="button" class="qbtn" style="min-height:44px" data-hlp="'+a[0]+'" aria-pressed="'+(mode===a[0])+'">'+a[1]+' · '+counts[a[0]]+'</button>';}).join('');
    return ArFold.html('hlp', 'Переписка', unread ? unread+' новых диалогов' : h.dialogs.length, '<p class="section-hint">Последние 90 дней · фильтры по источнику, вся история выбранного диалога</p><div class="qactions" style="display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:8px">'+filters+'</div>'+shown.map(dialog).join('')+(shown.length?'':'<p class="section-hint">Нет сообщений в этой категории</p>')+rules);
  }
  function click(b, reload){
    var a = b.dataset.hlp; if (!a) return false;
    var card = b.closest('.qcard');
    if(['all','unread','helper','vps','admin','publication'].indexOf(a)>=0){ mode=a; reload(); return true; }
    var uid = card && +card.dataset.hlpUid;
    if(a==='open'){
      expanded[uid]=!expanded[uid]; b.setAttribute('aria-expanded',expanded[uid]); card.querySelector('.ar-hlp-thread').hidden=!expanded[uid];
      if(expanded[uid] && +b.dataset.last)P.api('/api/taxi/arenda/helper-read',{tg_id:uid,id:+b.dataset.last}).catch(function(e){P.toast(e.message,true);});
      return true;
    }
    if(a==='send'){
      var input=card.querySelector('.ar-hlp-reply'), value=input.value.trim(); if(!value){P.toast('Напишите сообщение',true);return true;}
      if(!input.dataset.requestId)input.dataset.requestId=Date.now()+'-'+Math.random().toString(36).slice(2);
      P.busy(b,true); P.api('/api/taxi/arenda/helper-send',{tg_id:uid,text:value,request_id:input.dataset.requestId}).then(function(){delete drafts[uid];input.value='';P.toast('В очереди отправки');return reload();}).catch(function(e){P.toast(e.message,true);P.busy(b,false);});return true;
    }
    if (a === 'fix') { var f = card.querySelector('.ar-hlp-form'); f.hidden = !f.hidden; if (!f.hidden) f.querySelector('textarea').focus(); return true; }
    var body, ok;
    if (a === 'save') { var t = card.querySelector('.ar-hlp-text').value.trim(); if (!t) { P.toast('Напишите, как надо отвечать', true); return true; } body = { text: t }; ok = 'Поправка сохранена'; }
    else { body = { id: +b.dataset.id }; ok = 'Поправка снята'; }
    P.busy(b, true);
    P.api('/api/taxi/arenda/helper-rule', body).then(function(){ P.toast(ok); return reload(); }).catch(function(e){ P.toast(e.message, true); P.busy(b, false); });
    return true;
  }
  document.addEventListener('input',function(e){if(e.target.classList.contains('ar-hlp-reply')){var card=e.target.closest('[data-hlp-uid]');if(card)drafts[card.dataset.hlpUid]=e.target.value;}});
  return { html: html, click: click };
})();
