from unittest.mock import Mock

import pytest

from wsjtx_autopilot import hamlib


def stop_controller(monkeypatch, timeout=.25, ftx1=True):
    cat = hamlib.HamlibFtx1Controller("unused", 4800, timeout)
    cat._identified = True
    if ftx1:
        cat.detected_radio_model = hamlib.FTX1_RADIO_NAME
    clock = [0.]
    monkeypatch.setattr(hamlib, "time", Mock(monotonic=lambda: clock[0]))
    sock = cat._socket = Mock()
    return cat, sock, clock


@pytest.mark.parametrize("configured,budget", [(.05, .15), (.25, .35), (.33, .35), (.5, .5)])
def test_stop_ack_budget_only_after_send_and_restored_before_ptt_read(monkeypatch, configured, budget):
    cat, sock, clock = stop_controller(monkeypatch, configured)

    def receive(_):
        delay, data = next(replies)
        assert delay <= sock.settimeout.call_args.args[0]
        clock[0] += delay
        return data

    replies = iter([(budget * .6, b"RPRT "), (budget * .3, b"0\r\n"), (.01, b"0\n")])
    sock.recv.side_effect = receive
    assert cat.stop_transmit()
    assert sock.method_calls[0][0] == "sendall"
    assert cat.read_ptt() is False
    assert [c.args[0] for c in sock.sendall.call_args_list] == [b"T 0\n", b"t\n"]
    assert [c.args[0] for c in sock.settimeout.call_args_list] == pytest.approx([budget, budget * .4, configured])


def test_stop_ack_partial_reply_cannot_extend_deadline_or_replay(monkeypatch):
    cat, sock, clock = stop_controller(monkeypatch)

    def receive(_):
        clock[0] += .35
        return b"RPRT"

    sock.recv.side_effect = receive
    assert not cat.stop_transmit()
    sock.recv.assert_called_once()
    sock.sendall.assert_called_once_with(b"T 0\n")
    sock.close.assert_called_once()
    assert cat._socket is None


@pytest.mark.parametrize("reply", [b"", b"RPRT 0\n1\n", b"0\n", b"X" * 65, TimeoutError()])
def test_bad_stop_ack_drops_link_before_readback(monkeypatch, reply):
    cat, sock, _ = stop_controller(monkeypatch)
    sock.recv.side_effect = [reply]
    assert not cat.stop_transmit()
    sock.sendall.assert_called_once_with(b"T 0\n")
    sock.close.assert_called_once()


def test_rejected_stop_does_not_replace_actual_ptt(monkeypatch):
    cat, sock, _ = stop_controller(monkeypatch)
    sock.recv.side_effect = [b"RPRT -1\n", b"1\n"]
    assert not cat.stop_transmit()
    assert cat.read_ptt() is True


def test_generic_radio_keeps_configured_timeout(monkeypatch):
    cat, sock, _ = stop_controller(monkeypatch, ftx1=False)
    sock.recv.return_value = b"RPRT 0\n"
    assert cat.stop_transmit()
    sock.settimeout.assert_not_called()


@pytest.mark.parametrize("available,matching", [(True, True), (True, False), (False, False)])
def test_windows_slow_refusal_requires_free_port_and_matching_daemon(monkeypatch, available, matching):
    factory = Mock()
    factory.return_value.poll.return_value = None
    sock = Mock()
    sock.recv.side_effect = [b"rig_pathname=COM6\n", b"serial_speed=4800\n" if matching else b"9600\n"]
    monkeypatch.setattr(hamlib.socket, "create_connection", Mock(side_effect=[TimeoutError(), sock]))
    probe = Mock(return_value=available)
    monkeypatch.setattr(hamlib, "_windows_port_available", probe)
    monkeypatch.setattr(hamlib, "discover_rigctld", lambda *_: "rigctld")
    cat = hamlib.HamlibFtx1Controller("COM6", 4800, .25, process_factory=factory)
    assert cat.start() == matching
    probe.assert_called_once_with(cat.tcp_port)
    assert factory.called == available
    if available and not matching:
        sock.close.assert_called_once()
        factory.return_value.terminate.assert_called_once()
    cat.close()


def test_unexpected_error_never_starts_daemon(monkeypatch):
    factory = Mock()
    monkeypatch.setattr(hamlib.socket, "create_connection", Mock(side_effect=PermissionError()))
    monkeypatch.setattr(hamlib, "_windows_port_available", lambda _: True)
    assert not hamlib.HamlibFtx1Controller("COM6", 4800, .25, process_factory=factory).start()
    factory.assert_not_called()
