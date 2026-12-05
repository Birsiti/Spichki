"""Owner-only operational snapshot. No AI, writes, or service restarts."""
import json
import math
import subprocess
import time
from functools import lru_cache
from pathlib import Path

from db import db

STATE = Path.home() / '.local/state/tg-central/resource-monitor.json'
PROJECTS = (
    ('tg-assistant', 'TG Assistant', [('system', 'tg-central-matches.service', 'Шлюз ИИ'), ('user', 'tg-central-web@spihki-bot.service', 'Бот')]),
    ('by-taxi', 'BY Taxi', [('user', 'tg-central-web@bytaxi-api.service', 'API'), ('user', 'tg-central-web@bytaxi-site.service', 'Сайт'), ('user', 'tg-central-web@taxi-app.service', 'Мини-приложение'), ('user', 'tg-central-arenda@bot.service', 'Бот'), ('user', 'tg-central-arenda-collect.timer', 'Сбор'), ('user', 'tg-central-arenda@collect.service', 'Последний сбор'), ('user', 'tg-central-arenda-structure.timer', 'Разбор'), ('user', 'tg-central-arenda@structure.service', 'Последний разбор'), ('user', 'tg-central-arenda-check.timer', 'Проверщик'), ('user', 'tg-central-arenda@check.service', 'Последняя проверка'), ('user', 'tg-central-taxidigest.timer', 'Сводки'), ('user', 'tg-central-taxidigest.service', 'Последняя сводка')]),
    ('budni', 'Будни_BY', [('user', 'tg-central-web@budni-api.service', 'API'), ('user', 'tg-central-budni-praca.timer', 'Praca.by'), ('user', 'tg-central-budni-praca.service', 'Последний сбор'), ('user', 'tg-central-budni-structure.timer', 'Разбор'), ('user', 'tg-central-budni-structure.service', 'Последний разбор'), ('user', 'tg-central-budni-reader.timer', 'Telegram-сбор'), ('user', 'tg-central-budni-reader.service', 'Последний сбор Telegram')]),
    ('tg-studio', 'TG-Studio', [('user', 'tg-central-web@tgstudio-web.service', 'API'), ('user', 'tg-central-web@tgstudio-bot.service', 'Бот')]),
    ('zveroferma', 'Звероферма', []),
)

# The price guard is a production BY Taxi job; monitor both its schedule and its last result.
PROJECTS = tuple(
    (slug, title, units + [
        ('user', 'tg-central-price-guard.timer', 'Контроль цен'),
        ('user', 'tg-central-price-guard.service', 'Последний контроль цен'),
    ] if slug == 'by-taxi' else units)
    for slug, title, units in PROJECTS
)


def unit_status(unit, properties):
    if properties.get('LoadState') != 'loaded':
        return 'unknown'
    state, result = properties.get('ActiveState'), properties.get('Result')
    if state == 'failed' or result not in (None, '', 'success'):
        return 'down'
    if state == 'active':
        return 'ok'
    if state in ('activating', 'deactivating', 'reloading'):
        return 'warn'
    # Scheduled oneshot jobs are inactive between runs. Confirm at least one actual run.
    if unit.endswith('.service') and (properties.get('Type') == 'oneshot' or unit in {
        'tg-central-arenda@collect.service', 'tg-central-arenda@structure.service', 'tg-central-arenda@check.service',
    }):
        return 'ok' if result == 'success' and properties.get('ExecMainStartTimestampMonotonic', '0') != '0' else 'unknown'
    return 'down' if state == 'inactive' else 'unknown'


def read_units(scope, names):
    if not names:
        return {}
    command = ['systemctl'] + (['--user'] if scope == 'user' else [])
    command += ['show', '--no-pager', '-p', 'Id,LoadState,ActiveState,Result,Type,ExecMainStartTimestampMonotonic', *names]
    try:
        run = subprocess.run(command, capture_output=True, text=True, timeout=4)
    except (OSError, subprocess.TimeoutExpired):
        return {}
    out = {}
    for block in run.stdout.split('\n\n'):
        data = dict(line.split('=', 1) for line in block.splitlines() if '=' in line)
        if data.get('Id') in names:
            name = data['Id']
            status = unit_status(name, data)
            # systemd can unload idle units and forget their in-memory timestamps.
            # Recover the last terminal result from systemd's own journal records.
            if status == 'unknown' and data.get('ActiveState') == 'inactive' and name.endswith('.service'):
                status = journal_result(scope, name)
            out[name] = status
    return out


def journal_result(scope, unit):
    cmd = ['journalctl'] + (['--user'] if scope == 'user' else [])
    cmd += ['-u', unit, '-n', '30', '--no-pager', '-o', 'json', 'SYSLOG_IDENTIFIER=systemd']
    try:
        run = subprocess.run(cmd, capture_output=True, text=True, timeout=1)
        for line in reversed(run.stdout.splitlines()):
            msg = json.loads(line).get('MESSAGE', '')
            if msg.startswith('Finished ') or ': Deactivated successfully.' in msg:
                return 'ok'
            if msg.startswith('Failed to start ') or ": Failed with result '" in msg:
                return 'down'
    except (OSError, ValueError, AttributeError, subprocess.TimeoutExpired):
        pass
    return 'unknown'


def read_metrics(now):
    try:
        state = json.loads(STATE.read_text())
        age = now - float(state['timestamp'])
        if not 0 <= age <= 180:
            raise ValueError('stale')
        metrics = {k: float(state[k + '_percent']) for k in ('cpu', 'ram', 'disk')}
        if any(not math.isfinite(v) or not 0 <= v <= 100 for v in metrics.values()):
            raise ValueError('invalid metric')
        alerts = state.get('alerts', [])
        jobs = state.get('jobs', {})
        checks = [jobs.get('tg-central-project-backup.service'), jobs.get('tg-central-backup.service')]
        backup = 'warn' if any(r not in (None, 'success') for r in checks) else 'ok' if all(r == 'success' for r in checks) else 'unknown'
        # A success exit code does not establish the age of the latest copy.
        roots = Path.home() / '.local/state/tg-central/project-backups'
        expected = ('budni-live', 'dronenews', 'dronenews-world', 'spihki', 'taxichat-digest', 'tgstudio-bot')
        newest = [max((p.stat().st_mtime for p in (roots / name).glob('*') if p.is_file() and p.suffix in ('.db', '.dump')), default=0) for name in expected]
        if not all(newest) or now - min(newest) > 30 * 3600:
            backup = 'warn'
        return {'metrics': metrics, 'sample_at': state['timestamp'], 'backup': backup,
                'resource_alert': any(a in alerts for a in ('CPU_HIGH', 'CPU_CRITICAL', 'CPU_STEAL_HIGH', 'RAM_HIGH', 'DISK_HIGH'))}
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return {'metrics': {}, 'sample_at': None, 'backup': 'unknown', 'resource_alert': False}


@lru_cache(maxsize=1)
def infrastructure(bucket):
    now = time.time()
    names = {scope: sorted({u for _, _, units in PROJECTS for s, u, _ in units if s == scope}) for scope in ('user', 'system')}
    states = {s: read_units(s, names[s]) for s in names}
    projects = []
    for slug, title, units in PROJECTS:
        components = [{'label': label, 'status': states[s].get(u, 'unknown')} for s, u, label in units]
        values = [x['status'] for x in components]
        # A first run is pending, not an outage, when the corresponding timer is active.
        for i, component in enumerate(components):
            if i and component['status'] == 'unknown' and component['label'].startswith('Последн') and units[i-1][1].endswith('.timer') and components[i-1]['status'] == 'ok':
                component['label'] += ' (первый запуск ожидается)'
                values[i] = 'ok'
        if slug == 'budni':
            components.append({'label': 'Закрытый источник и Viber — не перенесены', 'status': 'unknown'})
            values.append('unknown')
        status = ('unknown' if not values or all(v == 'unknown' for v in values) else 'down' if values[0] == 'down' else 'warn' if any(v != 'ok' for v in values) else 'ok')
        projects.append({'slug': slug, 'name': title, 'status': status, 'components': components})
    return {'projects': projects, **read_metrics(now)}


def overview():
    out = dict(infrastructure(int(time.time() // 30)))
    try:
        out['reminders'] = db.q('SELECT id, text, fire_at FROM reminders WHERE sent=0 ORDER BY fire_at LIMIT 4')
    except Exception:
        out['reminders'] = None
    return out
