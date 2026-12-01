"""The interface every scheduling algorithm implements.

An algorithm subclasses :class:`Algorithm` and overrides the callbacks it needs.
It sees the building only through :class:`Context`, which is rebuilt from copies
of the visible state every tick.
"""

from __future__ import annotations

import random
from typing import Iterable, List, NamedTuple, Optional

from . import physics
from .physics import DOWN, UP, CarState, Stop, StopTime, TimeModel

__all__ = ["UP", "DOWN", "Stop", "StopTime", "HallCall", "ElevatorView", "Context", "Algorithm"]


class HallCall(NamedTuple):
    floor: int
    dir: str
    since: int


class ElevatorView:
    """Read-only view of one car at the current tick, plus its commands and helpers.

    Do not keep these objects across ticks; keep the elevator id instead.
    """

    __slots__ = ("id", "_car", "_ctx", "car_calls")

    def __init__(self, elevator_id: int, car: CarState, car_calls: Iterable[int], ctx: "Context"):
        self.id = elevator_id
        self._car = car
        self._ctx = ctx
        self.car_calls = frozenset(car_calls)

    # ---- state
    @property
    def position(self) -> float:
        return physics.position(self._car, self._ctx._tm)

    @property
    def floor(self) -> Optional[int]:
        """Floor the car is at or passing, or None between floors."""
        return physics.floor_at(self._car, self._ctx._tm)

    @property
    def motion(self) -> Optional[str]:
        return physics.motion_name(self._car)

    @property
    def state(self) -> str:
        return physics.state_name(self._car)

    @property
    def target(self) -> Optional[int]:
        return self._car.target

    @property
    def indicator(self) -> Optional[str]:
        return self._car.indicator

    @property
    def is_idle(self) -> bool:
        return physics.is_idle(self._car)

    @property
    def is_moving(self) -> bool:
        return physics.state_name(self._car) == "moving"

    @property
    def is_open(self) -> bool:
        return physics.is_open(self._car)

    @property
    def is_halted(self) -> bool:
        """Standing still at a floor (idle, open, or paused during a move)."""
        return physics.is_halted(self._car)

    # ---- commands
    def move_to(self, floor: int) -> None:
        self._ctx._command(self.id, "move_to", floor)

    def open(self, dir: Optional[str] = None) -> None:
        self._ctx._command(self.id, "open", dir)

    def stop(self) -> None:
        self._ctx._command(self.id, "stop", None)

    # ---- helpers
    def next_stoppable_floor(self) -> int:
        return physics.next_stoppable_floor(self._car, self._ctx._tm)

    def can_stop_at(self, floor: int) -> bool:
        return physics.can_stop_at(self._car, floor, self._ctx._tm)

    def eta(self, floor: int) -> int:
        """Tick at which the car would be halted at ``floor`` if sent there directly now."""
        return physics.route_times(self._car, [Stop(floor, open=False)], self._ctx.time, self._ctx._tm)[0].arrive

    def route_times(self, stops) -> List[StopTime]:
        """Arrival/departure tick of each stop if the car follows ``stops`` from now (see spec 7.3)."""
        return physics.route_times(self._car, stops, self._ctx.time, self._ctx._tm)

    def __repr__(self) -> str:
        return (f"Elevator({self.id}, pos={self.position:g}, {self.state}, motion={self.motion}, "
                f"target={self.target}, lamp={self.indicator}, calls={sorted(self.car_calls)})")


class Context:
    """Everything an algorithm may see and do during one tick."""

    def __init__(self, time: int, num_floors: int, cars: List[CarState], car_calls: List[Iterable[int]],
                 hall_calls: List[HallCall], tm: TimeModel, rng: random.Random):
        self.time = time
        self.num_floors = num_floors
        self.num_elevators = len(cars)
        self.hall_calls = hall_calls
        self.rng = rng
        self._tm = tm
        self._commands: list = []
        self._debug = None
        self._hall_set = {(h.floor, h.dir) for h in hall_calls}
        self.elevators = [ElevatorView(i, car, car_calls[i], self) for i, car in enumerate(cars)]

    def has_hall_call(self, floor: int, dir: str) -> bool:
        return (floor, dir) in self._hall_set

    def travel_time(self, a: int, b: int) -> int:
        """Ticks to travel from a halt at floor ``a`` to a halt at floor ``b``."""
        return abs(self._tm.units(a) - self._tm.units(b))

    def stop_duration(self) -> int:
        """Ticks the doors stay open after one ``open``."""
        return self._tm.T_stop

    def debug(self, obj) -> None:
        """Attach JSON-serializable data to this tick's frame (shown in the viewer)."""
        self._debug = obj

    def _command(self, elevator: int, kind: str, arg) -> None:
        self._commands.append((elevator, kind, arg))


class Algorithm:
    """Base class. Override any of the callbacks below."""

    #: Display name; defaults to the class name.
    name: Optional[str] = None

    def on_init(self, ctx: Context) -> None: ...
    def on_hall_call(self, ctx: Context, floor: int, dir: str) -> None: ...
    def on_hall_call_cleared(self, ctx: Context, floor: int, dir: str) -> None: ...
    def on_car_call(self, ctx: Context, elev: ElevatorView, floor: int) -> None: ...
    def on_car_call_cleared(self, ctx: Context, elev: ElevatorView, floor: int) -> None: ...
    def on_open(self, ctx: Context, elev: ElevatorView, floor: int, dir: Optional[str]) -> None: ...
    def on_idle(self, ctx: Context, elev: ElevatorView) -> None: ...
    def on_command_error(self, ctx: Context, elev: ElevatorView, command: dict, reason: str) -> None: ...
    def on_tick(self, ctx: Context) -> None: ...

    @classmethod
    def display_name(cls) -> str:
        return cls.name or cls.__name__
