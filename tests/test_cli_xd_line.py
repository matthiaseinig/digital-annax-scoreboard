"""The XD (penalty) line is optional at start: a missing port must not stop the service ."""
import logging

from stadionuhr.cli import open_xd_line


def test_no_xd_port_means_no_xd_line():
    assert open_xd_line(None, lambda: 1 / 0) == {}


def test_missing_xd_port_logs_and_runs_without_it(caplog):
    def fail():
        raise OSError(2, "could not open port /dev/ttyAMA3: No such file or directory")
    with caplog.at_level(logging.WARNING):
        assert open_xd_line("/dev/ttyAMA3", fail) == {}
    assert "/dev/ttyAMA3" in caplog.text


def test_xd_port_present_opens_the_line():
    line = object()
    assert open_xd_line("/dev/ttyAMA3", lambda: line) == {"xd": line}


def test_serial_exception_counts_as_missing():
    serial = __import__("serial")
    def fail():
        raise serial.SerialException("busy")
    assert open_xd_line("/dev/ttyAMA3", fail) == {}
