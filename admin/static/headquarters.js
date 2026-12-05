(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const tg = window.Telegram?.WebApp;
  const key = 'spihki_admin_token';
  const names = {ok: 'Работает', warn: 'Внимание', down: 'Не работает', unknown: 'Нет данных'};
  const icons = {'tg-assistant':'send','by-taxi':'car','budni':'work','tg-studio':'studio','zveroferma':'paw'};
  let token = '', busy = false, loaded = false;
  try { token = localStorage.getItem(key) || ''; } catch (_) {}
  function node(tag, cls, value) { const el = document.createElement(tag); if (cls) el.className = cls; if (value != null) el.textContent = value; return el; }
  function icon(name, cls = '') { const el = document.createElementNS('http://www.w3.org/2000/svg','svg'); const use = document.createElementNS(el.namespaceURI,'use'); use.setAttribute('href','#i-'+name); el.setAttribute('aria-hidden','true'); if(cls) el.setAttribute('class',cls); el.append(use); return el; }
  function state(value) { const s = names[value] ? value : 'unknown'; const el = node('span','state '+s); const dot = node('span','dot',{ok:'✓',warn:'!',down:'×',unknown:'?'}[s]); dot.setAttribute('aria-hidden','true'); el.append(dot,node('span','',names[s])); return el; }
  function renderProjects(projects) {
    const holder = $('project-list');
    const opened = new Set([...holder.querySelectorAll('details[open]')].map(e=>e.dataset.slug));
    const focused = document.activeElement?.closest('details')?.dataset.slug;
    const list = projects.map(p => {
      const detail = node('details','project'); detail.dataset.slug = p.slug; detail.open = opened.has(p.slug);
      const summary = node('summary'), tile = node('span','tile-icon'); tile.append(icon(icons[p.slug] || 'grid'));
      summary.append(tile,node('span','name',p.name),state(p.status),icon('arrow','chevron'));
      const more = node('div','details');
      if (!p.components?.length) more.append(node('p','empty',p.slug==='zveroferma'?'Внешний сервис LEADTEX. Автоматический мониторинг не подключён.':'Нет свежих данных.'));
      else p.components.forEach(c => { const row = node('div','component'); row.append(node('span','',c.label),state(c.status)); more.append(row); });
      const link = node('a','','Открыть проект в TG-Central'); link.href = '/central?project='+encodeURIComponent(p.slug); link.append(icon('arrow')); more.append(link);
      detail.append(summary,more); return detail;
    });
    holder.replaceChildren(...list);
    if (focused) list.find(el=>el.dataset.slug===focused)?.querySelector('summary')?.focus({preventScroll:true});
  }
  function localDate(value) {
    if (!value) return '—';
    const match = String(value).match(/^(\d{4})-(\d{2})-(\d{2})[T ](\d{2}:\d{2})/);
    if (!match) return String(value);
    const now = new Date().toLocaleDateString('sv-SE',{timeZone:'Europe/Minsk'});
    return match.slice(1,4).join('-')===now ? match[4] : `${match[3]}.${match[2]} ${match[4]}`;
  }
  function renderReminders(items) {
    if (!Array.isArray(items) || !items.length) { $('reminders').replaceChildren(node('p','empty',items ? 'Нет предстоящих напоминаний.' : 'Напоминания пока недоступны.')); return; }
    $('reminders').replaceChildren(...items.map(r => { const row = node('a','reminder'); row.href='/tasks'; row.append(icon('clock'),node('span','time',localDate(r.fire_at)),node('span','reminder-text',r.text),icon('arrow','chevron')); return row; }));
  }
  function render(data) {
    const projects=Array.isArray(data.projects)?data.projects:[];
    const ok=projects.filter(p=>p.status==='ok').length, unknown=projects.filter(p=>p.status==='unknown').length;
    const issues=projects.length-ok-unknown;
    $('summary').textContent=projects.length?`${ok} из ${projects.length} работают`:'Нет данных';
    const alerts=[]; if(issues) alerts.push(`${issues} требуют внимания`); if(unknown) alerts.push(`${unknown} без данных`); if(data.resource_alert) alerts.push('Нагрузка высокая');
    $('attention').textContent=alerts.join(' · ') || (projects.length?'Все системы в норме':'Состояние недоступно');
    $('attention').className='state '+(issues||data.resource_alert?'warn':unknown||!projects.length?'unknown':'ok');
    $('updated').textContent=data.sample_at?new Date(data.sample_at*1000).toLocaleTimeString('ru-RU',{timeZone:'Europe/Minsk',hour:'2-digit',minute:'2-digit'}):'Нет свежих данных';
    [...$('metrics').children].forEach((el,i)=> { const n=data.metrics?.[['cpu','ram','disk'][i]], valid=Number.isFinite(n); const value=el.querySelector('strong'), bar=el.querySelector('progress'); value.textContent=valid?`${Math.round(n)}%`:'—'; value.classList.toggle('warn',valid&&n>=80); bar.value=valid?n:0; bar.classList.toggle('warn',valid&&n>=80); bar.setAttribute('aria-label',`${['CPU','ОЗУ','Диск'][i]}: ${valid?Math.round(n)+'%':'нет данных'}`); });
    const b=data.backup||'unknown'; $('backup').className='backup '+b; $('backup').textContent='Бэкап: '+({ok:'в норме',warn:'требует внимания',unknown:'нет данных'}[b]||'нет данных');
    renderProjects(projects); renderReminders(data.reminders);
  }
  function gate(message) { $('gate').hidden=false; $('gate-message').textContent=message; $('dashboard').hidden=true; $('login').hidden=!!tg?.initData; }
  async function load(candidate) {
    if(busy) return; busy=true;
    const button=$('login').querySelector('button'); button.disabled=true;
    try { const headers={Accept:'application/json'}; if(tg?.initData) headers['X-Tg-Init-Data']=tg.initData; else if(candidate||token) headers['X-Admin-Token']=candidate||token;
      const controller=new AbortController(); const deadline=setTimeout(()=>controller.abort(),14000);
      let res; try{res=await fetch('/api/headquarters',{headers,cache:'no-store',credentials:'same-origin',signal:controller.signal});}finally{clearTimeout(deadline);}
      if(res.status===401||res.status===403) { token=''; try{localStorage.removeItem(key);}catch(_){} loaded=false; gate(tg?.initData?'Нет доступа. Закройте и откройте «Спички» из Telegram.':'Откройте «Спички» в Telegram или введите действующий код доступа.'); return; }
      if(!res.ok) throw Error('network'); const data=await res.json();
      if(candidate&&!tg?.initData){ token=candidate; try{localStorage.setItem(key,token);}catch(_){} }
      $('code').value=''; $('gate').hidden=true; $('dashboard').hidden=false; $('notice').textContent=''; render(data); loaded=true;
    } catch(_) { if(loaded){ $('updated').textContent='Связь прервана'; $('summary').textContent='Данные устарели'; $('attention').textContent='Повторим через минуту'; $('attention').className='state warn'; $('notice').textContent='Показано последнее полученное состояние, актуальность не подтверждена.'; } else gate('Не удалось получить данные. Повторите попытку или откройте приложение заново.'); }
    finally {busy=false;button.disabled=false;}
  }
  $('login').addEventListener('submit',e=>{e.preventDefault();load($('code').value);});
  const media=matchMedia('(prefers-color-scheme: light)');
  let theme='auto'; try{theme=localStorage.getItem('app_mode_override')||'auto';}catch(_){}
  function applyTheme(){ const mode=theme==='auto'?(tg?.initData?tg.colorScheme:(media.matches?'light':'dark')):theme; document.documentElement.dataset.theme=mode; document.querySelectorAll('[data-theme]').forEach(x=>{if(x.tagName==='BUTTON')x.setAttribute('aria-pressed',String(x.dataset.theme===theme));}); try{const bg=getComputedStyle(document.documentElement).getPropertyValue('--bg').trim();tg?.setHeaderColor(bg);tg?.setBackgroundColor(bg);}catch(_){} }
  $('theme').addEventListener('click',()=>{$('theme-menu').hidden=!$('theme-menu').hidden;$('theme').setAttribute('aria-expanded',String(!$('theme-menu').hidden));});
  $('theme-menu').addEventListener('click',e=>{const b=e.target.closest('button[data-theme]');if(!b)return;theme=b.dataset.theme;try{localStorage.setItem('app_mode_override',theme);}catch(_){}applyTheme();$('theme-menu').hidden=true;$('theme').setAttribute('aria-expanded','false');});
  $('about').addEventListener('click',()=>{if($('about-dialog').showModal)$('about-dialog').showModal();});
  document.querySelectorAll('.bottom a[href^="#"]').forEach(a=>a.addEventListener('click',()=>{document.querySelectorAll('.bottom a').forEach(x=>x.removeAttribute('aria-current'));a.setAttribute('aria-current','page');}));
  try{tg?.ready();tg?.expand();tg?.BackButton?.hide();tg?.onEvent('themeChanged',applyTheme);}catch(_){}
  media.addEventListener?.('change',applyTheme);applyTheme();load();
  setInterval(()=>{if(!document.hidden&&(loaded||tg?.initData||token))load();},60000);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden&&(loaded||tg?.initData||token))load();});
})();
