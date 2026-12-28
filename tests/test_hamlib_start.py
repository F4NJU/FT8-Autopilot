from unittest.mock import Mock

import pytest

from wsjtx_autopilot import hamlib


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
