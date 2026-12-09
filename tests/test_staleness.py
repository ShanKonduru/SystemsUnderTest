"""SW-APP-05 (TC-APP-05): 'data stale' banner when no measurement has arrived for > 15 s."""

from refox.app import Banner, StalenessMonitor


def _stream(mon, start, end):
    for t in range(start, end + 1):
        mon.on_measurement(float(t))


def test_stale_banner_after_15s_without_data():
    mon = StalenessMonitor()
    mon.on_connect(0.0)
    _stream(mon, 1, 20)
    assert mon.banner(30.0) is Banner.NONE
    assert mon.banner(35.0) is Banner.NONE
    assert mon.banner(36.0) is Banner.STALE      # 16 s without a measurement


def test_no_banner_while_data_flows():
    mon = StalenessMonitor()
    mon.on_connect(0.0)
    for t in range(1, 120):
        mon.on_measurement(float(t))
        assert mon.banner(t + 0.9) is Banner.NONE


def test_disconnected_banner_while_link_down():
    mon = StalenessMonitor()
    mon.on_connect(0.0)
    _stream(mon, 1, 10)
    mon.on_disconnect(11.0)
    assert mon.banner(12.0) is Banner.DISCONNECTED


def test_stale_banner_after_reconnect_without_data():
    """Link drops and comes back but no measurement follows: the banner must appear again."""
    mon = StalenessMonitor()
    mon.on_connect(0.0)
    _stream(mon, 1, 20)
    mon.on_disconnect(22.0)
    mon.on_connect(30.0)
    assert mon.banner(46.0) is Banner.STALE      # 16 s after reconnect, 26 s after the last value
