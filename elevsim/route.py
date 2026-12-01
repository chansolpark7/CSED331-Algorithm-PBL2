"""RoutePlan: drive one car through an ordered list of stops (spec 7.4).

Using this utility is optional, but it keeps every algorithm driving cars the
same way, and ``ElevatorView.route_times(plan.stops)`` predicts exactly what
``update`` will do.
"""

from __future__ import annotations

from typing import Iterator, List, Optional, Tuple

from .algorithm import Context
from .physics import Stop, StopTime, take_group


class RoutePlan:
    def __init__(self, elevator_id: int):
        self.elevator = elevator_id
        self.stops: List[Stop] = []
        self.served: List[Tuple[int, Stop]] = []

    # ---- editing
    def add(self, floor: int, dir: Optional[str] = None, open: bool = True) -> "RoutePlan":
        self.stops.append(Stop(floor, dir, open))
        return self

    def insert(self, index: int, floor: int, dir: Optional[str] = None, open: bool = True) -> "RoutePlan":
        self.stops.insert(index, Stop(floor, dir, open))
        return self

    def set(self, stops) -> "RoutePlan":
        self.stops = [s if isinstance(s, Stop) else Stop(*s) if isinstance(s, tuple) else Stop(s) for s in stops]
        return self

    def remove(self, floor: int, dir=...) -> int:
        """Remove stops at ``floor`` (only with lamp ``dir`` if given). Returns how many."""
        before = len(self.stops)
        self.stops = [s for s in self.stops if not (s.floor == floor and (dir is ... or s.dir == dir))]
        return before - len(self.stops)

    def clear(self) -> None:
        self.stops.clear()

    def __len__(self) -> int:
        return len(self.stops)

    def __iter__(self) -> Iterator[Stop]:
        return iter(self.stops)

    def __repr__(self) -> str:
        return f"RoutePlan({self.elevator}, {self.stops})"

    # ---- driving
    def times(self, ctx: Context) -> List[StopTime]:
        return ctx.elevators[self.elevator].route_times(self.stops)

    def update(self, ctx: Context) -> None:
        """Issue this tick's commands for the car. Call once per tick."""
        e = ctx.elevators[self.elevator]
        served_here = False
        while self.stops:
            first = self.stops[0]
            if e.is_halted and e.floor == first.floor:
                end, needs_open, d = take_group(self.stops, 0, first.floor, e.is_open, e.indicator)
                if end == 0:
                    end, needs_open, d = take_group(self.stops, 0, first.floor, False, None)
                self.served.extend((ctx.time, s) for s in self.stops[:end])
                del self.stops[:end]
                served_here = True
                if needs_open:
                    e.open(d)
                    if self.stops and self.stops[0].floor != first.floor:
                        e.move_to(self.stops[0].floor)
                    elif e.target is not None:
                        e.move_to(first.floor)      # stay here: cancel a leftover target
                    return
                continue
            e.move_to(first.floor)
            return
        if served_here and e.target is not None:
            e.move_to(e.floor)                      # plan finished here: cancel a leftover target

    def to_json(self) -> list:
        """Compact form for ``ctx.debug``."""
        return [[s.floor, s.dir, s.open] for s in self.stops]
