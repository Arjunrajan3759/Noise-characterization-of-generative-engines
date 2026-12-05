import harness


def test_version() -> None:
    assert isinstance(harness.__version__, str) and harness.__version__
