# изменено 2026-12-02 12:49
from admin.arenda_db import _contact_owner_groups


def test_category_counts():
    def row(no, kind, people, count, verified):
        return (no, kind, 'Объявление', '', 'Минск', [], ['@owner'], [42], '',
                people, count, 0, 0, 0, ['@owner'] if verified else [])
    groups = _contact_owner_groups([
        row(1, 'car_rent', [101, 102], 3, False),
        row(2, 'car_rent', [102, 103], 2, False),
        row(3, 'driver_wanted', [101, 104], 2, True),
    ])
    assert len(groups) == 1
    g = groups[0]
    assert g['people'] == 4 and g['presses'] == 7 and g['confirmed']
    assert g['by_kind']['car_rent']['people'] == 3
    assert g['by_kind']['car_rent']['presses'] == 5
    assert not g['by_kind']['car_rent']['confirmed']
    assert g['by_kind']['driver_wanted']['people'] == 2
    assert g['by_kind']['driver_wanted']['confirmed']


if __name__ == '__main__':
    test_category_counts()
    print('OK: distinct people and verification by category')
