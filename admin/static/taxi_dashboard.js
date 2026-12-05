(function(){
  'use strict';
  var P=Pult, $=P.$, esc=P.esc, sources={}, errors={}, updated={}, actions={};
  function number(n){return n == null ? '—' : Number(n).toLocaleString('ru-RU');}
  function epoch(v){return v ? Date.parse(/[zZ]|[+-]\d\d:?\d\d$/.test(v) ? v : v.replace(' ','T')+'Z') : NaN;}
  function digestStatus(d, now){
    now=now == null ? Date.now() : now;
    var t=d.timer || {}, h=d.heartbeat, age=(now-epoch(h && h.beat_at))/60000, hour=new Date(now+10800000).getUTCHours();
    if(t.active===false)return {tone:'bad',label:'таймер остановлен'};
    if(t.active!==true)return {tone:'idle',label:'таймер не проверен'};
    if(hour<7)return {tone:'idle',label:'ночная пауза'};
    if(age>=0 && age<=150)return {tone:'ok',label:'работает'};
    if(hour===7)return {tone:'idle',label:'ожидает утренний запуск'};
    return {tone:'warn',label:'нет свежего запуска'};
  }
  function metric(label,value,detail,tab){return '<button type="button" class="tx-metric" data-overview-tab="'+tab+'"><span>'+esc(label)+'</span><strong>'+esc(number(value))+'</strong><small>'+esc(detail)+'</small></button>';}
  function row(label,detail,tone,status,attr){return '<'+(attr?'button type="button" '+attr:'div')+' class="tx-overview-row"><span><strong>'+esc(label)+'</strong><small>'+esc(detail)+'</small></span><span class="tx-state '+tone+'">'+esc(status)+'</span></'+(attr?'button':'div')+'>';}
  function service(label,value,detail){return row(label,detail,value===true?'ok':value===false?'bad':'idle',value===true?'Работает':value===false?'Не работает':'Не проверено');}
  function render(){
    var c=errors.chats?null:sources.chats, a=errors.arenda?null:sources.arenda, st=c&&c.stats, p=a&&a.pipeline;
    var dates=Object.keys(updated).filter(function(k){return !errors[k];}).map(function(k){return updated[k];});
    $('txOverviewUpdated').textContent=dates.length?'Минское время · данные '+P.fmtWhen(new Date(Math.min.apply(null,dates)).toISOString())+(errors.chats||errors.arenda?' · частично недоступны':''):'Данные пока недоступны';
    $('txOverviewMetrics').innerHTML=metric('Сообщения в чатах',st&&st.messages_today,'за сегодня','chats')+metric('Посты в канале',st&&st.posts_today,'из созданных сегодня','chats')+metric('Новые объявления',a&&a.fresh&&a.fresh.today,'за сегодня','arenda')+metric('В ленте такси',a&&a.active,'активные объявления','arenda');
    var attention=[];
    function task(label,n,key){if(n>0)attention.push(row(label,'Открыть и обработать','warn',number(n)+((key==='mod'&&n===30||key==='rep'&&n===50||key==='inv'&&n===100)?'+':''),'data-overview-attention="'+key+'"'));}
    if(a){task('Объявления на проверке',(a.moderation||[]).filter(function(x){return x.status==='pending';}).length,'mod');task('Карточки с жалобами',(a.reports||[]).length,'rep');task('Подтвердить номера',a.owners&&(a.owners.claims||[]).length,'own');task('Приглашённые владельцы',(a.invites||[]).filter(function(x){return x.status==='pending';}).length,'inv');task('Реклама заканчивается за 48 ч',a.ads_ending,'ads');}
    if(a)task('Не читаются источники аренды',(a.sources||[]).filter(function(x){return x.active&&x.last_ok===false;}).length,'sources');
    if(c){var manual=(c.queue||[]).filter(function(x){return String(x.publish_at).indexOf('9999')===0;}).length;if(manual)attention.push(row('Ручные публикации','Ожидают решения','warn',number(manual),'data-overview-chat="queue"'));var failed=(c.channels||[]).filter(function(x){return x.active&&x.status==='error';}).length;if(failed)attention.push(row('Не читаются чаты','Проверить источники','warn',number(failed),'data-overview-chat="sources"'));}
    if(!a||!c)attention.push(row('Данные неполные','Проверка задач не завершена','idle','Нет данных'));
    $('txOverviewAttention').innerHTML=attention.join('')||'<p class="tx-clean">✓ Открытых дел нет</p>';
    var ds=c?digestStatus(c):{tone:'idle',label:'не проверено'};
    var next=function(v){return v?'Следующий '+P.fmtWhen(v):'Расписание не подтверждено';};
    function scheduled(label,active,n,last,extra){return row(label,(last?'Последний '+P.fmtWhen(last)+' · ':'')+next(n)+(extra||''),active===false?'bad':'idle',active===false?'Остановлен':active===true&&n?'По расписанию':'Не проверено');}
    $('txOverviewServices').innerHTML=service('Мини-приложение',p&&p.api_ok,'API каталога')+service('Telegram-бот',p&&p.bot_ok,'BY Taxi')+row('Чаты и сводки',c?(c.settings.hourly_posts?'Почасовые посты включены':'Почасовые посты выключены')+' · '+next(c.timer&&c.timer.next):'Нет данных',ds.tone,ds.label)+scheduled('Сбор объявлений',p&&p.collect_timer_active,p&&p.next_collect,p&&p.last_collect)+scheduled('Разбор объявлений',p&&p.structure_timer_active,p&&p.next_structure,p&&p.last_structure,p?' · в очереди '+number(p.pending):'');
  }
  function set(key,data){sources[key]=data;errors[key]=false;updated[key]=Date.now();render();}
  window.TaxiOverview={digestStatus:digestStatus,setChats:function(d){set('chats',d);},setArenda:function(d){set('arenda',d);},failed:function(k){errors[k]=true;render();},back:function(){return actions.back&&actions.back();},init:function(a){actions=a;$('paneOverview').addEventListener('click',function(e){var b=e.target.closest('button');if(!b)return;if(b.dataset.overviewTab)a.navigate(b.dataset.overviewTab);else if(b.dataset.overviewAttention)a.attention(b.dataset.overviewAttention);else if(b.dataset.overviewChat)a.chats(b.dataset.overviewChat);else if(b.id==='txRefresh'){b.disabled=true;Promise.resolve(a.refresh()).finally(function(){b.disabled=false;});}});render();}};
})();
