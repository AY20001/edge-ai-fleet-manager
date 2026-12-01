from app.demo_data import demo_rows
from app.sync import prepare_rows

def test_demo_inventory():
    rows = prepare_rows(demo_rows())
    assert len(rows) == 120
    assert len({r['mac_address'] for r in rows}) == 120
    assert all(r['ip_address'].startswith('192.0.2.') for r in rows)
