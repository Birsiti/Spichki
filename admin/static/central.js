(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const tg = window.Telegram?.WebApp;
  const storageKey = "tg-central-session-v1";
  let token = "", project = null, dialog = null, epoch = 0, timer = null;
  let dialogs = [], tasks = [], waiting = false, sending = false, pending = null;
  // Existing conversations remain recoverable in the archive; project memory is untouched.
  const freshSince = 1796311751;
  let archive = false, dialogsOffset = 0, dialogLoad = 0;
  let initialProject = new URLSearchParams(location.search).get("project");
  const descriptions = {
    "tg-central": "TG-Central · диалоги и поиск по памяти проекта",
    "tg-assistant": "Личный ИИ · идеи, планы и общие дела",
    "by-taxi": "Такси, аренда и сводки",
    "budni": "Вакансии, работа и публикации",
    "zveroferma": "Проект «Звероферма»",
    "tg-studio": "Студия ботов и мини-приложений"
  };
  const notice = message => { $("notice").textContent = message || ""; };
  const element = (tag, cls, value) => {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (value != null) node.textContent = String(value);
    return node;
  };
  const errorText = e => ({
    401: "Сессия истекла. Закройте мини-приложение и откройте его заново из Telegram.",
    409: "В этом диалоге уже обрабатывается запрос. Дождитесь ответа.",
    429: "Слишком много запросов. Повторите через минуту.",
    503: "Шлюз временно недоступен. Попробуйте позже."
  }[e.status] || "Не удалось выполнить запрос. Попробуйте ещё раз.");
  function remember(value) {
    try { if (value) sessionStorage.setItem(storageKey, JSON.stringify(value)); else sessionStorage.removeItem(storageKey); } catch (_) {}
  }
  async function api(path, body, key) {
    const headers = { Accept: "application/json" };
    if (path !== "session" && token) headers.Authorization = "Bearer " + token;
    if (body !== undefined) headers["Content-Type"] = "application/json";
    if (key) headers["Idempotency-Key"] = key;
    const res = await fetch("/matches/v1/" + path, { method: body === undefined ? "GET" : "POST", headers, body: body === undefined ? undefined : JSON.stringify(body), cache: "no-store", credentials: "same-origin" });
    if (!res.ok) {
      if (res.status === 401) { token = ""; remember(null); }
      throw Object.assign(new Error("request"), { status: res.status });
    }
    return res.json();
  }
  function renderScreen(screen) {
    clearTimeout(timer);
    epoch++;
    ["projects", "project", "chat"].forEach(s => { $(s).hidden = s !== screen; });
    notice("");
    $("retry").hidden = true;
    window.scrollTo(0, 0);
    return epoch;
  }
  function card(title, details, callback) {
    const button = element("button", "central-card");
    button.type = "button";
    button.append(element("strong", "", title));
    if (details) button.append(element("span", "", details));
    button.addEventListener("click", callback);
    return button;
  }
  const path = () => "projects/" + project.slug;
  const messagesPath = () => path() + "/dialogs/" + dialog.id + "/messages";
  function date(value) {
    if (!value) return "";
    const d = new Date(typeof value === "number" ? value * 1000 : value);
    return isNaN(d) ? "" : d.toLocaleString("ru-RU", { dateStyle: "medium", timeStyle: "short" });
  }
  async function connect() {
    const current = renderScreen("");
    project = dialog = null;
    $("page-title").textContent = "TG-Central";
    $("retry").hidden = true;
    notice("Подключаемся к TG-Central…");
    try {
      let saved;
      try { saved = JSON.parse(sessionStorage.getItem(storageKey)); } catch (_) {}
      if (saved?.token && Date.now() < saved.until) token = saved.token;
      if (!token) {
        if (!tg?.initData) { notice("Откройте «Спички» из Telegram, чтобы войти в личный раздел."); return; }
        const session = await api("session", { init_data: tg.initData });
        token = session.token;
        remember({ token, until: Date.now() + session.expires_in * 1000 });
      }
      const data = await api("projects");
      if (epoch !== current) return;
      renderScreen("projects");
      const projects = [...data.projects].sort((a,b) => Number(b.slug === "tg-assistant") - Number(a.slug === "tg-assistant"));
      $("project-list").replaceChildren(...projects.map(p => card(p.name, descriptions[p.slug], () => openProject(p))));
      const requested = projects.find(p => p.slug === initialProject);
      initialProject = null;
      if (requested) await openProject(requested);
    } catch (e) {
      if (epoch !== current) return;
      notice(errorText(e));
      $("retry").hidden = e.status === 401;
    }
  }
  function back() {
    if (sending) return;
    if (dialog) { openProject(project); return; }
    if (project) { connect(); return; }
    location.href = "/";
  }
  async function openProject(p) {
    project = p; dialog = null; dialogs = []; pending = null;
    archive = false; dialogsOffset = 0;
    $("history-title").textContent = "Новые диалоги";
    $("history-toggle").textContent = "Архив";
    $("history-toggle").setAttribute("aria-pressed", "false");
    const current = renderScreen("project");
    $("page-title").textContent = p.name;
    $("dialog-title").value = "";
    $("search").value = "";
    $("results").replaceChildren();
    $("dialog-list").replaceChildren();
    showTab(false);
    await loadDialogs(current, false);
  }
  function showTab(memory) {
    $("dialogs-panel").hidden = memory;
    $("memory-panel").hidden = !memory;
    $("dialogs-tab").setAttribute("aria-pressed", String(!memory));
    $("memory-tab").setAttribute("aria-pressed", String(memory));
    notice("");
  }
  async function loadDialogs(current, more) {
    const request = ++dialogLoad, archived = archive;
    const projectPath = path();
    let offset = more ? dialogsOffset : 0, page = [], hasMore = true, found = [];
    $("more-dialogs").disabled = true;
    $("history-toggle").disabled = true;
    try {
      do {
        const data = await api(projectPath + "/dialogs?limit=20&offset=" + offset);
        if (epoch !== current || request !== dialogLoad) return;
        page = data.dialogs; offset += page.length; hasMore = page.length === 20;
        found.push(...page.filter(d => archived ? d.created_at < freshSince : d.created_at >= freshSince));
        if (!archived && page.some(d => d.created_at < freshSince)) hasMore = false;
      } while (archived && hasMore && found.length === 0);
      dialogsOffset = offset;
      dialogs = more ? dialogs.concat(found.filter(d => !dialogs.some(x => x.id === d.id))) : found;
      $("dialog-list").replaceChildren(...dialogs.map(d => card(d.title, date(d.created_at), () => openDialog(d))));
      if (!dialogs.length) $("dialog-list").append(element("p", "central-note", archived ? "Архив пуст." : "Чистый лист. Создайте новый диалог."));
      $("more-dialogs").hidden = !hasMore;
    } catch (e) { if (epoch === current) notice(errorText(e)); }
    finally { if(request === dialogLoad){ $("more-dialogs").disabled = false; $("history-toggle").disabled = false; } }
  }
  async function openDialog(d) {
    dialog = d; tasks = []; waiting = false; pending = null;
    const current = renderScreen("chat");
    $("page-title").textContent = d.title;
    $("chat-project").textContent = project.name;
    $("messages").replaceChildren();
    $("message").value = "";
    $("more-messages").hidden = true;
    $("send").disabled = true;
    await loadMessages(current);
  }
  function renderMessages() {
    const nodes = [];
    for (const task of [...tasks].reverse()) {
      const box = element("article", "central-message");
      const question = element("div", "central-item question");
      question.append(element("strong", "", "Вы"), element("p", "central-text", task.message));
      const answer = element("div", "central-item answer");
      answer.append(element("strong", "", "Codex"));
      const content = task.status === "succeeded" ? (task.answer || "Ответ отсутствует.") : task.status === "failed" ? "Не удалось обработать сообщение. Попробуйте отправить его заново." : task.status === "running" ? "Готовит ответ…" : "В очереди…";
      answer.append(element("p", "central-text " + (task.status === "succeeded" ? "" : "pending"), content));
      box.append(question, answer);
      nodes.push(box);
    }
    $("messages").replaceChildren(...nodes);
    if (!tasks.length) $("messages").append(element("p", "central-note", "Начните разговор — история сохранится в этом проекте."));
    waiting = tasks.some(t => t.status === "queued" || t.status === "running");
    $("send").disabled = waiting || sending;
    $("send").textContent = waiting ? "Ожидаем ответ…" : sending ? "Отправляем…" : "Отправить";
  }
  async function loadMessages(current, more = false) {
    if (epoch !== current) return;
    clearTimeout(timer);
    $("more-messages").disabled = true;
    try {
      const offset = more ? tasks.length : 0;
      const data = await api(messagesPath() + "?limit=20&offset=" + offset);
      if (epoch !== current) return;
      if (more) tasks = tasks.concat(data.tasks.filter(t => !tasks.some(x => x.id === t.id)));
      else tasks = data.tasks.concat(tasks.filter(t => !data.tasks.some(x => x.id === t.id)));
      if (more || tasks.length <= 20) $("more-messages").hidden = data.tasks.length < 20;
      renderMessages();
      if (waiting) timer = setTimeout(() => loadMessages(current), 4500);
    } catch (e) {
      if (epoch !== current) return;
      notice(errorText(e));
      if (e.status !== 401 && waiting) timer = setTimeout(() => loadMessages(current), 12000);
      else if (!waiting && e.status !== 401) $("send").disabled = false;
    } finally { $("more-messages").disabled = false; }
  }
  function requestKey() {
    return [...crypto.getRandomValues(new Uint8Array(24))].map(x => x.toString(16).padStart(2, "0")).join("");
  }
  $("new-dialog").addEventListener("submit", async e => {
    e.preventDefault();
    const current = epoch, button = e.currentTarget.querySelector("button");
    const title = $("dialog-title").value.trim();
    if (!title) return;
    button.disabled = true; notice("");
    try {
      const d = await api(path() + "/dialogs", { title });
      if (epoch === current) await openDialog({ ...d, title });
    } catch (err) { if (epoch === current) notice(errorText(err)); }
    finally { button.disabled = false; }
  });
  $("search-form").addEventListener("submit", async e => {
    e.preventDefault();
    const current = epoch, button = e.currentTarget.querySelector("button");
    const q = $("search").value.trim();
    if (!q) return;
    notice(""); button.disabled = true;
    $("results").replaceChildren(element("p", "central-note", "Ищем…"));
    try {
      const data = await api(path() + "/search?" + new URLSearchParams({ q, limit: 20 }));
      if (current !== epoch) return;
      const nodes = data.results.map(r => {
        const item = element("details", "central-item");
        item.append(element("summary", "", r.title || "Запись"), element("small", "", r.git_path || r.kind || ""), element("p", "central-text", r.markdown || ""));
        return item;
      });
      $("results").replaceChildren(...(nodes.length ? nodes : [element("p", "central-note", "Ничего не найдено.")]));
    } catch(err) { if (current === epoch) { $("results").replaceChildren(); notice(errorText(err)); } }
    finally { button.disabled = false; }
  });
  $("send-form").addEventListener("submit", async e => {
    e.preventDefault();
    const current = epoch, message = $("message").value.trim();
    if (!message || waiting || sending) return;
    if (!pending || pending.message !== message) pending = { message, key: requestKey() };
    sending = true; $("send").disabled = true; $("send").textContent = "Отправляем…"; notice("");
    try {
      await api(messagesPath(), { message }, pending.key);
      if (current !== epoch) return;
      pending = null; $("message").value = ""; waiting = true;
    } catch(err) {
      if (current !== epoch) return;
      notice(errorText(err));
      if (err.status === 409) waiting = true;
    } finally {
      sending = false;
      if (current === epoch) {
        if (waiting) await loadMessages(current);
        else renderMessages();
      }
    }
  });
  $("retry").addEventListener("click", connect);
  $("central-back").addEventListener("click", back);
  $("dialogs-tab").addEventListener("click", () => showTab(false));
  $("memory-tab").addEventListener("click", () => showTab(true));
  $("history-toggle").addEventListener("click", () => {
    archive = !archive; dialogs = []; dialogsOffset = 0;
    $("history-title").textContent = archive ? "Архив диалогов" : "Новые диалоги";
    $("history-toggle").textContent = archive ? "Новые" : "Архив";
    $("history-toggle").setAttribute("aria-pressed", String(archive));
    $("dialog-list").replaceChildren(); $("more-dialogs").hidden = true; notice("");
    loadDialogs(epoch, false);
  });
  $("more-dialogs").addEventListener("click", () => loadDialogs(epoch, true));
  $("more-messages").addEventListener("click", () => loadMessages(epoch, true));
  Pult.boot({ back: false });
  if (tg?.BackButton) { tg.BackButton.show(); tg.BackButton.onClick(back); }
  connect();
})();
