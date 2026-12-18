"""Tests for protocol parsing, transforms, and command builders."""

from __future__ import annotations

import importlib
import sys
import types
from pathlib import Path

_PKG_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "hame_relay"


def _load_modules():
    if "hame_relay_unit" not in sys.modules:
        pkg = types.ModuleType("hame_relay_unit")
        pkg.__path__ = [str(_PKG_DIR)]
        sys.modules["hame_relay_unit"] = pkg
    transforms = importlib.import_module("hame_relay_unit.transforms")
    protocol = importlib.import_module("hame_relay_unit.protocol")
    return transforms, protocol


transforms, protocol = _load_modules()


def test_network_info_normalization():
    raw_venus = "cd=26,dev_net_info:ip:192.168.1.50,gate:192.168.1.1,mask:255.255.255.0,dns:1.1.1.1"
    parsed = transforms.parse_raw_payload(raw_venus)
    assert parsed["ip"] == "192.168.1.50"
    assert parsed["gate"] == "192.168.1.1"
    assert parsed["mask"] == "255.255.255.0"
    assert parsed["dns"] == "1.1.1.1"

    raw_mini = "net_info=ip:10.0.0.5,gate:10.0.0.1"
    parsed_mini = transforms.parse_raw_payload(raw_mini)
    assert parsed_mini["ip"] == "10.0.0.5"
    assert parsed_mini["gate"] == "10.0.0.1"


def test_ct002_carryless_energy_transform():
    fn = transforms.ct002_energy()
    assert fn("12.50kwh") == 12500
    assert fn("2.100kwh") == 3000  # 2 kWh + 100 hundredths = 3.00 kWh
    assert fn("0.05kwh") == 50


def test_hmi_total_energy_halving_and_wrap_correction():
    fn = transforms.hmi_total_energy(202)
    # Buggy firmware <= 202: base = ele_s - ele_m = 1000 - 200 = 800 -> true = (200 + 1600)/100 = 18.0
    assert fn({"ele_s": "1000", "ele_m": "200", "ver_s": "202"}) == 18.0
    # Fixed firmware > 202: uses ele_s / 100 directly
    assert fn({"ele_s": "1000", "ele_m": "200", "ver_s": "203"}) == 10.0


def test_b2500_v2_parsing_and_commands():
    fam = protocol.get_device_family("HMA-1")
    assert fam is not None
    assert fam.family_id == "b2500_v2"

    payload = (
        "pe=82,kn=2240,do=90,p1=1,p2=2,w1=300,w2=150,vv=226,"
        "o1=1,o2=0,g1=250,g2=0,tl=22,th=26,tc=1500,tf=800,md=1,am=1,fc=1,st=120"
    )
    values = transforms.parse_raw_payload(payload)
    runtime = fam.messages[0]
    assert runtime.is_message(values)
    state = protocol.parse_message_fields(values, runtime.fields)
    assert state["battery_percentage"] == 82
    assert state["total_input_power"] == 450
    assert state["total_output_power"] == 250
    assert state["charging_mode"] == "chargeThenDischarge"
    assert state["adaptive_mode"] is True
    assert state["surplus_feed_in"] is True
    assert state["smart_meter_power"] == 120

    # Sentinel >= 60000 should be ignored
    sentinel_values = transforms.parse_raw_payload(payload.replace("st=120", "st=65535"))
    sentinel_state = protocol.parse_message_fields(sentinel_values, runtime.fields)
    assert "smart_meter_power" not in sentinel_state

    # Check command generation
    dod_spec = next(e for e in fam.entities if e.key == "discharge_depth")
    assert dod_spec.command_builder(85, {}, "HMA-1") == "cd=11,md=85"


def test_venus_parsing_and_commands():
    fam = protocol.get_device_family("HMG-50")
    assert fam is not None
    assert fam.family_id == "venus"

    payload = (
        "tot_i=8848,tot_o=7097,ele_d=537,ele_m=8848,grd_d=328,grd_m=7097,"
        "grd_o=613,cel_s=2,cel_p=327,cel_c=64,dev_n=149,wor_m=0,cts_m=1,"
        "bac_u=1,mcp_w=2500,mdp_w=2500,dod=88,wif_s=55,wifi_n=MyWiFi"
    )
    values = transforms.parse_raw_payload(payload)
    state = protocol.parse_message_fields(values, fam.messages[0].fields)
    assert state["battery_percentage"] == 64
    assert state["battery_status"] == "discharging"
    assert state["working_mode"] == "automatic"
    assert state["ac_power"] == 613
    assert state["daily_charging_energy"] == 5.37
    assert state["wifi_rssi"] == -55
    assert state["backup_enabled"] is True

    wm_spec = next(e for e in fam.entities if e.key == "working_mode")
    assert wm_spec.command_builder("ai", state, "HMG-50") == "cd=2,md=5,nl=1"


def test_ct002_vs_smr_routing():
    ct002 = protocol.get_device_family("HME-4")
    smr = protocol.get_device_family("HME-3")
    assert ct002 is not None and ct002.family_id == "ct002"
    assert smr is not None and smr.family_id == "smr"

    # TPM2 uses `dir=` while HME-4 uses `p1=` for phase measurement reversal
    p1_switch = next(e for e in ct002.entities if e.key == "phase1_measurement_reversed")
    assert p1_switch.command_builder(True, {}, "HME-4") == "cd=5,p1=1"
    assert p1_switch.command_builder(True, {}, "TPM2-0") == "cd=5,dir=1"


def test_hmi_and_jupiter_families():
    jupiter = protocol.get_device_family("JPLS-8H")
    hmi = protocol.get_device_family("HMI-2000")
    mini = protocol.get_device_family("VNSEMINI-0")
    assert jupiter is not None and jupiter.family_id == "jupiter"
    assert hmi is not None and hmi.family_id == "hmi"
    assert mini is not None and mini.family_id == "venus_e_mini" and mini.beta is True
