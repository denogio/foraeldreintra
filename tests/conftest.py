"""Shared fixtures: synthetic pages from ``tests/fixtures`` and the demo children."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import aioresponses.core
import pytest
from aiohttp import ClientResponse

from foraeldreintra.models import Child

FIXTURES = Path(__file__).parent / "fixtures"
BASE_URL = "https://demo.m.skoleintra.dk"
HOME_URL = f"{BASE_URL}/parent/1001/Anna_B%C3%B8gh/Index"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


@pytest.fixture
def anna() -> Child:
    return Child(id="1001", slug="Anna_B%C3%B8gh", class_name="1A")


class _CompatClientResponse(ClientResponse):
    """aioresponses 0.7.9 does not pass ``stream_writer``, which aiohttp >= 3.14 requires."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        kwargs.setdefault("stream_writer", SimpleNamespace(output_size=0))
        super().__init__(*args, **kwargs)


@pytest.fixture(autouse=True)
def _aioresponses_compat(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(aioresponses.core, "ClientResponse", _CompatClientResponse)
