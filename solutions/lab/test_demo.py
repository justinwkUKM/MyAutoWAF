from demo import report


def test_zone_baselines():
    assert list(report()) == [
        ("docs.test", 120.0, 120, 0, "QUIET"),
        ("shop.test", 20.0, 120, 100, "REVIEW"),
    ]
