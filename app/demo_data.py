"""Deterministic fictional fleet inventory; no live devices."""
def demo_rows(count=120):
    return [dict(source_row=i+2, mac_address=f"02:00:00:00:{i//256:02x}:{i%256:02x}", ip_address=f"192.0.2.{i+1}", project_name=f"Demo site {i%6+1}", license_name="DEMO", license_start="01/01/2026", license_expiry="31/12/2027", storage="256 GB", person_owner="Demo team", ssh_port="22", ssh_username="demo", board_type=["Orin NX","Orin Nano","AGX Orin"][i%3], channel="4", duration="12 months") for i in range(count)]
