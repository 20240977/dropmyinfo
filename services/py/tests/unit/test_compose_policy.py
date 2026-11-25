"""compose 정책 검사기 위반 사례 (LOC-004/005, NFR-SEC-001/002)."""

import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "check_compose", pathlib.Path(__file__).resolve().parents[4] / "scripts" / "check_compose.py"
)
assert spec and spec.loader
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

ROOT = "C:/DMI"


def cfg(**services):
    return {"services": services, "networks": {"backend": {"internal": True}, "egress": {}}}


def test_valid_config_passes():
    c = cfg(
        web={"ports": [{"published": "17831", "host_ip": "127.0.0.1"}]},
        postgres={"volumes": [{"type": "bind", "source": r"C:\DMI\postgres"}], "networks": {"backend": {}}},
    )
    assert mod.check(c, ROOT) == []


def test_named_volume_rejected():
    c = cfg(postgres={"volumes": [{"type": "volume", "source": "pgdata"}]})
    c["volumes"] = {"pgdata": {}}
    assert len(mod.check(c, ROOT)) == 2


def test_mount_outside_data_root_rejected():
    c = cfg(api={"volumes": [{"type": "bind", "source": "C:/Users/Ming/OneDrive/x"}]})
    assert any("데이터 루트 밖" in e for e in mod.check(c, ROOT))


def test_sibling_prefix_is_outside():
    c = cfg(api={"volumes": [{"type": "bind", "source": "C:/DMI2/x"}]})
    assert mod.check(c, ROOT)


def test_port_must_bind_loopback_and_be_allowed():
    c = cfg(
        web={"ports": [{"published": "17831", "host_ip": "0.0.0.0"}]},
        postgres={"ports": [{"published": "5432", "host_ip": "127.0.0.1"}]},
    )
    errors = mod.check(c, ROOT)
    assert any("127.0.0.1" in e for e in errors)
    assert any("postgres" in e for e in errors)


def test_internal_service_on_egress_rejected():
    c = cfg(redis={"networks": {"egress": {}}})
    assert any("internal" in e for e in mod.check(c, ROOT))
