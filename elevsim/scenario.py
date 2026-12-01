"""Scenario loading and validation (spec section 3)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, NamedTuple, Union

from .physics import TimeModel


class Request(NamedTuple):
    t: int
    s: int
    d: int
    n: int = 1


@dataclass
class Scenario:
    num_floors: int
    num_elevators: int
    requests: List[Request]
    name: str = "scenario"
    start_floors: List[int] = field(default_factory=list)
    time_model: TimeModel = field(default_factory=TimeModel)
    max_time: int = 0
    seed: int = 0

    def __post_init__(self) -> None:
        if not self.start_floors:
            self.start_floors = [1] * self.num_elevators
        self.requests = sorted((Request(*r) for r in self.requests), key=lambda r: r.t)  # stable
        if not self.max_time:
            last = self.requests[-1].t if self.requests else 0
            self.max_time = last + 10000
        self.validate()

    def validate(self) -> None:
        def check(cond: bool, msg: str) -> None:
            if not cond:
                raise ValueError(f"scenario {self.name!r}: {msg}")

        check(_is_int(self.num_floors) and self.num_floors >= 2, "num_floors must be an integer >= 2")
        check(_is_int(self.num_elevators) and self.num_elevators >= 1, "num_elevators must be an integer >= 1")
        check(len(self.start_floors) == self.num_elevators, "start_floors must have one entry per elevator")
        for f in self.start_floors:
            check(_is_int(f) and 1 <= f <= self.num_floors, f"start floor {f} out of range")
        tm = self.time_model
        check(_is_int(tm.T_floor) and tm.T_floor >= 1, "T_floor must be an integer >= 1")
        check(_is_int(tm.T_stop) and tm.T_stop >= 1, "T_stop must be an integer >= 1")
        check(_is_int(self.max_time) and self.max_time >= 1, "max_time must be a positive integer")
        for i, r in enumerate(self.requests):
            where = f"request {i} {tuple(r)}"
            check(all(_is_int(v) for v in r), f"{where}: values must be integers")
            check(r.t >= 0, f"{where}: t must be >= 0")
            check(1 <= r.s <= self.num_floors and 1 <= r.d <= self.num_floors, f"{where}: floor out of range")
            check(r.s != r.d, f"{where}: s and d must differ")
            check(r.n >= 1, f"{where}: n must be >= 1")

    # ---- conversion
    @classmethod
    def from_dict(cls, data: dict) -> "Scenario":
        tm = data.get("time_model") or {}
        return cls(
            name=data.get("name", "scenario"),
            num_floors=data["num_floors"],
            num_elevators=data["num_elevators"],
            start_floors=list(data.get("start_floors") or []),
            time_model=TimeModel(T_floor=tm.get("T_floor", 1), T_stop=tm.get("T_stop", 2)),
            max_time=data.get("max_time", 0),
            seed=data.get("seed", 0),
            requests=[tuple(r) for r in data.get("requests", [])],
        )

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "num_floors": self.num_floors,
            "num_elevators": self.num_elevators,
            "start_floors": list(self.start_floors),
            "time_model": {"T_floor": self.time_model.T_floor, "T_stop": self.time_model.T_stop},
            "max_time": self.max_time,
            "seed": self.seed,
            "requests": [list(r) for r in self.requests],
        }

    def save(self, path: Union[str, Path]) -> None:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, indent=1)


def load_scenario(source: Union[str, Path, dict, Scenario]) -> Scenario:
    """Accept a path, a dict or a Scenario."""
    if isinstance(source, Scenario):
        return source
    if isinstance(source, dict):
        return Scenario.from_dict(source)
    path = Path(source)
    with path.open(encoding="utf-8") as fh:
        data = json.load(fh)
    data.setdefault("name", path.stem)
    return Scenario.from_dict(data)


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)
