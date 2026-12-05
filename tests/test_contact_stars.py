# изменено 2026-12-02 12:38
from admin.arenda_db import _contact_owner_groups


def row(no, key, owner, confirmed):
    return (no, 'car_rent', 'Авто', '', 'Минск', [], [key], [owner], '',
            [100], 1, 0, 0, 0, [key] if confirmed else [])


def test_contact_stars():
    groups = _contact_owner_groups([
        row(1, '@one', 101, False),
        row(2, '@two', 101, True),
        row(3, '@three', 102, False),
    ])
    by_no = {x['no']: (g, x) for g in groups for x in g['items']}
    assert len(groups) == 2
    assert by_no[1][0]['confirmed'] is True
    assert by_no[1][0]['name'] == '@two'
    assert by_no[1][1]['confirmed'] is False
    assert by_no[2][1]['confirmed'] is True
    assert by_no[3][0]['confirmed'] is False
    assert by_no[1][0]['people'] == 1


if __name__ == '__main__':
    test_contact_stars()
    print('OK: confirmed contact, grouping, and unconfirmed owner')
