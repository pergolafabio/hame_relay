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

    # Check command generation (non-flash default and flash override)
    dod_spec = next(e for e in fam.entities if e.key == "discharge_depth")
    assert dod_spec.command_builder(85, {}, "HMA-1") == "cd=19,md=85"
    assert dod_spec.command_builder(85, {"use_flash_commands": True}, "HMA-1") == "cd=5,md=85"

    cm_spec = next(e for e in fam.entities if e.key == "charging_mode")
    assert cm_spec.command_builder("chargeThenDischarge", {}, "HMA-1") == "cd=17,md=1"
    assert cm_spec.command_builder("chargeDischargeSimultaneously", {}, "HMA-1") == "cd=17,md=0"

    am_spec = next(e for e in fam.entities if e.key == "adaptive_mode")
    assert am_spec.command_builder(True, {}, "HMA-1") == "cd=18,md=1"
    assert am_spec.command_builder(False, {}, "HMA-1") == "cd=18,md=0"

    sf_spec = next(e for e in fam.entities if e.key == "surplus_feed_in")
    assert sf_spec.command_builder(True, {}, "HMA-1") == "cd=31,touchuan_disa=0"
    assert sf_spec.command_builder(False, {}, "HMA-1") == "cd=31,touchuan_disa=1"

    fr_spec = next(e for e in fam.entities if e.key == "factory_reset")
    assert fr_spec.command_builder("PRESS", {}, "HMA-1") == "cd=11"

    sync_spec = next(e for e in fam.entities if e.key == "sync_time")
    assert sync_spec.command_builder("PRESS", {}, "HMA-1").startswith("cd=8,yy=")
    assert sync_spec.command_builder("PRESS", {}, "HMA-1").endswith(",wy=0")

    # B2500 V1 specifics
    v1 = protocol.get_device_family("HMB-1")
    assert v1 is not None
    thresh = next(e for e in v1.entities if e.key == "battery_output_threshold")
    assert thresh.command_builder(400, {}, "HMB-1") == "cd=6,md=400"
    out1 = next(e for e in v1.entities if e.key == "output1_enabled")
    assert out1.command_builder(True, {"output2_enabled": True}, "HMB-1") == "cd=4,md=3"


def test_venus_parsing_and_commands():
    fam = protocol.get_device_family("HMG-50")
    assert fam is not None
    assert fam.family_id == "venus"

    payload = (
        "tot_i=8848,tot_o=7097,ele_d=537,ele_m=8848,grd_d=328,grd_m=7097,"
        "grd_f=0,grd_o=613,grd_t=3,gct_s=1,cel_s=3,cel_p=327,cel_c=64,dev_n=149,"
        "wor_m=0,cts_m=1,bac_u=1,led=1,fu=1|0,api=1,peak_status=1,mcp_w=2500,"
        "mdp_w=2500,dod=88,wif_s=55,wifi_n=MyWiFi"
    )
    values = transforms.parse_raw_payload(payload)
    state = protocol.parse_message_fields(values, fam.messages[0].fields)
    assert state["battery_soc"] == 64
    assert state["battery_capacity"] == 3270  # cel_p * 10 Wh
    assert state["battery_working_status"] == "discharging"
    assert state["working_status"] == "discharging"
    assert state["ct_status"] == "connected"
    assert state["working_mode"] == "automatic"
    assert state["combined_power"] == 613
    assert state["daily_charging_capacity"] == 5.37
    assert state["wifi_signal_strength"] == -55
    assert state["backup_enabled"] is True
    assert state["led_enabled"] is True
    assert state["surplus_feed_in"] is True
    assert state["local_api_enabled"] is True
    assert state["peak_shaving"] is True

    # cel_s=1 is notWorking (idle), cel_s=2 is charging
    idle_vals = transforms.parse_raw_payload(payload.replace("cel_s=3", "cel_s=1"))
    assert protocol.parse_message_fields(idle_vals, fam.messages[0].fields)["battery_working_status"] == "notWorking"
    chg_vals = transforms.parse_raw_payload(payload.replace("cel_s=3", "cel_s=2"))
    assert protocol.parse_message_fields(chg_vals, fam.messages[0].fields)["battery_working_status"] == "charging"

    wm_spec = next(e for e in fam.entities if e.key == "working_mode")
    assert wm_spec.command_builder("automatic", state, "HMG-50") == "cd=2,md=0"
    assert wm_spec.command_builder("manual", state, "HMG-50") == "cd=2,md=1"
    assert wm_spec.command_builder("ai", state, "HMG-50") == "cd=2,md=5,nl=1"

    backup_spec = next(e for e in fam.entities if e.key == "backup_enabled")
    assert backup_spec.command_builder(True, state, "HMG-50") == "cd=11,bc=1"

    surplus_spec = next(e for e in fam.entities if e.key == "surplus_feed_in")
    assert surplus_spec.command_builder(True, state, "HMG-50") == "cd=43,full_d=1"

    api_spec = next(e for e in fam.entities if e.key == "local_api_enabled")
    assert api_spec.command_builder(True, state, "HMG-50") == "cd=30,api=1"

    dod_spec = next(e for e in fam.entities if e.key == "depth_of_discharge")
    assert dod_spec.command_builder(88, state, "HMG-50") == "cd=56,dod=0"
    assert dod_spec.command_builder(85, state, "HMG-50") == "cd=56,dod=85"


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

    # Jupiter commands
    j_cmd = {e.key: e.command_builder for e in jupiter.entities if e.command_builder}
    assert j_cmd["working_mode"]("automatic", {}, "JPLS-8H") == "cd=2,md=1"
    assert j_cmd["working_mode"]("manual", {}, "JPLS-8H") == "cd=2,md=2"
    assert j_cmd["working_mode"]("ai", {}, "JPLS-8H") == "cd=2,md=5,nl=1"
    assert j_cmd["discharge_depth"](80, {}, "JPLS-8H") == "cd=56,dod=80"
    assert j_cmd["surplus_feed_in"](True, {}, "JPLS-8H") == "cd=13,full_d=1"
    assert j_cmd["bluetooth_advertising"](True, {}, "JPLS-8H") == "cd=57,adv=1"
    assert j_cmd["factory_reset"]("PRESS", {}, "JPLS-8H") == "cd=5,rs=2"

    # Venus E Mini commands
    m_cmd = {e.key: e.command_builder for e in mini.entities if e.command_builder}
    assert m_cmd["working_mode"]("automatic", {}, "VNSEMINI-0") == "cd=02,md=0"
    assert m_cmd["working_mode"]("ups", {}, "VNSEMINI-0") == "cd=02,md=1"
    assert m_cmd["working_mode"]("manual", {}, "VNSEMINI-0") == "cd=02,md=2"
    assert m_cmd["working_mode"]("ai", {}, "VNSEMINI-0") == "cd=02,md=3"
    assert m_cmd["discharge_depth"](85, {}, "VNSEMINI-0") == "cd=44,do=85"
    assert m_cmd["led_enabled"](True, {}, "VNSEMINI-0") == "cd=56,led=0"
    assert m_cmd["led_enabled"](False, {}, "VNSEMINI-0") == "cd=56,led=1"
    assert m_cmd["bluetooth_advertising"](True, {}, "VNSEMINI-0") == "cd=55,adv=2"
    assert m_cmd["bluetooth_advertising"](False, {}, "VNSEMINI-0") == "cd=55,adv=1"

    # HMI commands
    h_cmd = {e.key: e.command_builder for e in hmi.entities if e.command_builder}
    assert h_cmd["max_output_power"](800, {}, "HMI-2000") == "cd=8,p1=800"
    assert h_cmd["grid_connection_ban"](True, {}, "HMI-2000") == "cd=22,p1=1"
    assert h_cmd["grid_connection_ban"](False, {}, "HMI-2000") == "cd=22,p1=0"


def test_every_control_entity_across_all_families_builds_valid_cd_payload():
    for fam in protocol.ALL_FAMILIES:
        sample_type = fam.device_types[0]
        for spec in fam.entities:
            if spec.kind in ("switch", "number", "select", "button"):
                assert spec.command_builder is not None, f"{fam.family_id}.{spec.key} missing command_builder"
                if spec.kind == "switch":
                    for val in (True, False):
                        payload = spec.command_builder(val, {}, sample_type)
                        assert payload and payload.startswith("cd="), f"{fam.family_id}.{spec.key}"
                elif spec.kind == "number":
                    val = spec.min_value if spec.min_value is not None else 50
                    payload = spec.command_builder(val, {}, sample_type)
                    assert payload and payload.startswith("cd="), f"{fam.family_id}.{spec.key}"
                elif spec.kind == "select":
                    assert spec.options, f"{fam.family_id}.{spec.key} has no options"
                    for opt in spec.options:
                        payload = spec.command_builder(opt, {}, sample_type)
                        assert payload and payload.startswith("cd="), f"{fam.family_id}.{spec.key}={opt}"
                elif spec.kind == "button":
                    payload = spec.command_builder("PRESS", {}, sample_type)
                    assert payload and payload.startswith("cd="), f"{fam.family_id}.{spec.key}"
