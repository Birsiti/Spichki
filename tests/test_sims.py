"""Проверка sims_db без боевых данных: настройки в памяти, логи во временной папке."""
import os, tempfile
from admin import sims_db as S

mem = {}
S.db.get_setting = lambda k, d=None: mem.get(k, d)
S.db.set_setting = lambda k, v: mem.__setitem__(k, v)
tmp = tempfile.mkdtemp()
S.H = tmp
os.makedirs(tmp + "/arenda-bot/deploy")
log = tmp + "/arenda-bot/deploy/by.arenda.outreach.l1.log"
sess = tmp + "/arenda-bot/outreach_l1.session"
open(log, "w").write("старое: PeerFlood\n")
open(sess, "w").write("x")
ok = True
def check(name, cond):
    global ok
    print(("ok  " if cond else "FAIL"), name); ok &= bool(cond)

l1 = lambda: [x for x in S.overview() if x["key"] == "l1"][0]
check("старое в логе при первом чтении не считается", l1()["problem"] is None)
open(log, "a").write("[заход] PeerFloodError: too many requests\n")
check("новый PeerFlood → ограничен, жёлтый", l1()["problem"]["kind"] == "flood" and l1()["status"] == "warn")
open(log, "a").write("telethon.errors.PhoneNumberBannedError\n")
check("бан важнее спама → красный «заблокирован»", l1()["status"] == "bad" and "заблокирован" in l1()["status_text"])
check("сессии нет у остальных задач → «не все задачи» не мешает показать бан", l1()["problem"]["kind"] == "ban")

S._now = lambda: S.datetime(2026, 11, 16, 12, 0, tzinfo=S.MINSK)
S.set_dates("l1", connected="2026-06-20")
x = l1()
check("срок от подключения +5 мес", x["due"] == "2026-11-20" and x["due_state"] == "soon")
S.set_dates("l1", topup_today=True)
check("«Пополнил сегодня» сдвигает срок", l1()["topup"] == S._now().date().isoformat() and l1()["due_state"] == "ok")
try:
    S.set_dates("l1", topup="2099-01-01"); check("дата из будущего отвергается", False)
except ValueError:
    check("дата из будущего отвергается", True)

sent = []
S.set_dates("l1", connected="", topup="2026-06-12")          # срок 12.11 — прошёл
S._now = lambda: S.datetime(2026, 11, 16, 12, 0, tzinfo=S.MINSK)
S.remind_tick(lambda t: sent.append(t) or True)
S.remind_tick(lambda t: sent.append(t) or True)
check("напоминание в день/после срока — одно, не повторяется", len(sent) == 1 and "пора пополнить" in sent[0])
S._now = lambda: S.datetime(2026, 11, 16, 22, 0, tzinfo=S.MINSK)
S.set_dates("l2", topup="2026-06-20")
S.remind_tick(lambda t: sent.append(t) or True)
check("ночью не пишет", len(sent) == 1)
S._now = lambda: S.datetime(2026, 11, 16, 11, 0, tzinfo=S.MINSK)
S.remind_tick(lambda t: sent.append(t) or True)
check("за неделю до срока — «пополнить до»", len(sent) == 2 and "пополнить до 20.11" in sent[1])
print("ВСЁ ОК" if ok else "ЕСТЬ ОШИБКИ")
raise SystemExit(0 if ok else 1)
