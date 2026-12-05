import os
import sys
from pathlib import Path
from time import monotonic

sys.path.insert(0, str(Path(__file__).parent))
try:
    import arenda_db as db
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from admin import arenda_db as db

def item(no, kind='car_rent', confirmed=False):
    return dict(no=no, kind=kind, title='Same name', confirmed=confirmed)

groups = db._owner_rating_groups([
    (item(1), [], 'Same name', ['a']),
    (item(2, confirmed=True), [5], '', ['a', 'b']),
    (item(3, 'driver_wanted'), [], '', ['b']),
    (item(4), [], 'Same name', ['c']),
    (item(5), [], '', []),
    (item(6), [], '', []),
], {})
assert len(groups) == 4
assert [x['no'] for x in groups[0]['items']] == [1, 2, 3]
assert (groups[0]['cars'], groups[0]['parks'], groups[0]['confirmed']) == (2, 1, True)
assert not groups[0]['items'][0]['confirmed']
assert all(not x['confirmed'] for x in groups[1:])
print('GROUPING_OK')

if os.getenv('BUDNI_DATABASE_URL'):
    import psycopg
    from psycopg.rows import dict_row
    t = monotonic()
    with psycopg.connect(db.DATABASE_URL, row_factory=dict_row) as conn:
        with conn.cursor() as cur:
            data = db._verified(cur, all_owners=True)
            verified = db._verified(cur)
    items = [x for g in data['groups'] for x in g['items']]
    assert len({x['no'] for x in items}) == len(items) == data['cars'] + data['parks']
    assert {x['no'] for x in verified['items']} <= {x['no'] for x in items}
    assert all(x['price'] is None for x in items if x['ask'])
    counts = [g['cars'] + g['parks'] for g in data['groups']]
    assert counts == sorted(counts, reverse=True)
    print('LIVE_READONLY_OK owners=%d cars=%d parks=%d verified=%d seconds=%.2f' % (data['owners'], data['cars'], data['parks'], sum(x['confirmed'] for x in items), monotonic()-t))
    if os.getenv('CHECK_FEED_PARITY'):
        from server import db as live_db, listings as l
        expected = set()
        for kind in ('car_rent', 'car_own', 'driver_wanted'):
            where, args = l._filters(kind, '', None, None)
            src = 'arenda.listings l'
            if kind == 'driver_wanted':
                src = (f'(SELECT DISTINCT ON ({l.PARK_KEY}) l.* FROM arenda.listings l WHERE '
                       + ' AND '.join(where) + f' ORDER BY {l.PARK_KEY}, {l.SELF_POST} DESC, {l.VERIFIED} DESC, {l.FRESH} DESC, l.source DESC, l.post_msg_id DESC) l')
                where = ['TRUE']
            expected.update(x['no'] for x in live_db.q('SELECT l.no FROM '+src+' WHERE '+' AND '.join(where), args))
        assert expected == {x['no'] for x in items}
        print('FEED_PARITY_OK', len(expected))
