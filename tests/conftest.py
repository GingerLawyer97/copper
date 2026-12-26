import httpx
import pytest

import fakes
from copper import net


@pytest.fixture(autouse=True)
def offline(tmp_path, monkeypatch):
    monkeypatch.setenv("COPPER_HOME", str(tmp_path / "home"))
    monkeypatch.setattr(net, "TRANSPORT", httpx.MockTransport(fakes.handle))
    fakes.bump["n"] = 1
