"""Read-only integration check; run from ~/arenda-bot with PYTHONPATH=$PWD ./run.sh ~/spihki/tests/test_arenda_verified_parity.py."""
import sys
from pathlib import Path
from server import db, listings as l

sys.path.insert(0, str(Path.home() / 'spihki'))
from admin.arenda_db import _verified

with db.conn().cursor() as cur:
    actual = _verified(cur)

expected = set()
for kind in ('car_rent', 'car_own', 'driver_wanted'):
    where, args = l._filters(kind, '', None, None)
    src = 'arenda.listings l'
    if kind == 'driver_wanted':
        src = (f'(SELECT DISTINCT ON ({l.PARK_KEY}) l.* FROM arenda.listings l WHERE '
               + ' AND '.join(where) + f' ORDER BY {l.PARK_KEY}, {l.SELF_POST} DESC, {l.VERIFIED} DESC, {l.FRESH} DESC, l.source DESC, l.post_msg_id DESC) l')
        where = ['TRUE']
    rows = db.q(f'SELECT l.no FROM {src} WHERE ' + ' AND '.join(where) + f' AND ({l.VERIFIED} OR {l.SELF_POST})', args)
    expected.update(x['no'] for x in rows)

got = {x['no'] for x in actual['items']}
assert got == expected, (got - expected, expected - got)
assert len(got) == actual['cars'] + actual['parks'] == len(actual['items'])
assert actual['with_photo'] == sum(x['photo'] for x in actual['items'])
print('OK: совпадение всех карточек с правилами ленты', len(got))

all_grouped = [x['no'] for g in actual['groups'] for x in g['items']]
assert len(all_grouped) == len(set(all_grouped)) == len(got)
assert set(all_grouped) == got
assert sum(g['cars'] for g in actual['groups']) == actual['cars']
assert sum(g['parks'] for g in actual['groups']) == actual['parks']
assert actual['owners'] == len(actual['groups'])
print('OK: группы владельцев', actual['owners'])
