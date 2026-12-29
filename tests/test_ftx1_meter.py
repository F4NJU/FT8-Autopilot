"""Replay the rigctld wire protocol. No serial port or daemon required."""
from unittest.mock import Mock

import pytest

from wsjtx_autopilot.hamlib import HamlibFtx1Controller


def controller(version="4.7.2", pc="PC2065;", meter="RM5050;", identity="ID0840"):
    cat = HamlibFtx1Controller("unused", 4800, .25)
    replies = {"f": "14074000", "\\get_info": identity, "\\send_raw ; AC;": "AC101;",
               "\\hamlib_version": f"rigctl(d), Hamlib {version} 64-bit",
               "\\send_raw ; PC;": pc, "\\send_raw ; RM5;": meter,
               "l RFPOWER_METER_WATTS": "8"}
    cat._command = Mock(side_effect=replies.__getitem__)
    return cat


@pytest.mark.parametrize("reply,watts", [
    ("PC2065;", 65), ("PC1005;", 5), ("PC1011;", None), ("PC2101;", None),
    ("PC2065", None), ("PC2065;PC2100;", None), (None, None),
])
def test_ftx1_setpoint_read_on_open_hamlib_session(reply, watts):
    cat = controller(pc=reply)
    assert cat.identify()
    cat._command.reset_mock()
    assert cat.read_configured_power() == watts
    cat._command.assert_called_once_with("\\send_raw ; PC;")


@pytest.mark.parametrize("reply,watts", [
    ("RM5000;", 0), ("RM5050;", 5), ("RM5050000;", 5), ("RM5052;", 5.5),
    ("RM5053;", 5.75), ("RM5059;", 7.25), ("RM5070;", 10),
    ("RM5095;", 20), ("RM5125;", 40), ("RM5150;", 65), ("RM5235;", 150),
    ("RM5236;", None), ("RM5050999;", None), ("RM505;", None), ("RM6050;", None),
    ("RM5050", None), ("?", None), (None, None),
])
def test_spa1_reads_only_the_raw_meter(reply, watts):
    cat = controller(meter=reply)
    assert cat.read_power() == watts
    assert cat._command.call_args.args == ("\\send_raw ; RM5;",)
    assert all(call.args[0] != "l RFPOWER_METER_WATTS" for call in cat._command.call_args_list)


@pytest.mark.parametrize("version", ["4.7.0", "4.7.1", "4.7.2"])
def test_legacy_detection_only_once_per_connection(version):
    cat = controller(version)
    assert cat.read_power() == cat.read_power() == 5
    assert cat.last_power_rm5 == 50
    assert [c.args[0] for c in cat._command.call_args_list].count("\\hamlib_version") == 1
    cat.close()
    assert cat.last_power_rm5 is None
    cat._command = controller("4.8.0")._command
    assert cat.read_power() == 8
    assert cat.last_power_rm5 is None


@pytest.mark.parametrize("options", [
    {"version": "4.7.20"}, {"version": "4.8.0"}, {"version": "unknown"},
    {"pc": "PC1005;"}, {"pc": "PC2999;"}, {"pc": None}, {"identity": "ID9999"},
])
def test_native_watts_are_never_converted_again(options):
    cat = controller(**options)
    assert cat.read_power() == 8
    assert cat.last_power_rm5 is None
    assert all(c.args[0] != "\\send_raw ; RM5;" for c in cat._command.call_args_list)


@pytest.mark.parametrize("voltage,reply,expected", [
    (True, "RM8209;", 209), (False, "RM7000000;", 0), (False, "RM7255000;", 255),
    (True, "RM7209;", None), (False, "RM7256;", None), (True, "RM8209001;", None),
    (True, "RM8209;RM8209;", None), (False, None, None),
])
def test_supply_meter_raw_readback(voltage, reply, expected):
    cat = controller()
    assert cat.identify()
    cat._command = Mock(return_value=reply)
    assert cat.read_supply_meter(voltage=voltage) == expected
    cat._command.assert_called_once_with("\\send_raw ; RM8;" if voltage else "\\send_raw ; RM7;")


def test_multiline_banner_is_drained_before_pc_query():
    cat = HamlibFtx1Controller("unused", 4800, .25)
    cat._socket = Mock()
    cat._socket.recv.side_effect = [b"rigctl(d), Hamlib 4.7.", b"2 64-bit\n\nCopyright\nRP",
                                    b"RT 0\n", b"PC2005;\n"]
    cat._select_power_meter()
    assert cat._use_spa1_rm5
    assert cat._socket.recv.call_count == 4


def test_truncated_version_disconnects_without_a_power_read():
    cat = HamlibFtx1Controller("unused", 4800, .25)
    sock = cat._socket = Mock()
    sock.recv.side_effect = [b"rigctl(d), Hamlib 4.7.2\n", b""]
    cat._select_power_meter()
    assert cat._socket is None and not cat._use_spa1_rm5
    sock.sendall.assert_called_once_with(b"\\hamlib_version\n")
