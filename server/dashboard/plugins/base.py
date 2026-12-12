from typing import Literal, Protocol

from pydantic import BaseModel

from dashboard.points import Point


class CardSpec(BaseModel):
    plugin: str
    type: Literal["timeseries", "containers"]
    title: str
    series: list[str]


class Plugin(Protocol):
    name: str
    every_seconds: int
    card: CardSpec

    def collect(self, now: float) -> list[Point]: ...

    def snapshot(self) -> dict | None: ...
