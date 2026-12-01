"""Time model and car motion.

This module is shared by the simulator and by the helpers that algorithms call
(``eta``, ``route_times``, ...). Keeping both in one place guarantees that the
predictions algorithms make match what the simulator actually does.

Positions are integers in *units*: one floor is ``T_floor`` units, and a moving
car advances exactly one unit per tick. Floor ``f`` is at unit
``(f - 1) * T_floor``.
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from typing import NamedTuple, Optional, Sequence

UP = "up"
DOWN = "down"
DIRECTIONS = (UP, DOWN)


@dataclass(frozen=True)
class TimeModel:
    T_floor: int = 1
    T_stop: int = 2

    def units(self, floor: int) -> int:
        return (floor - 1) * self.T_floor


class Stop(NamedTuple):
    """One planned visit of a car.

    open=True with dir UP/DOWN: open the doors with that lamp.
    open=True with dir None:    open the doors without a lamp (drop off only).
    open=False:                 halt there with the doors closed (pass / park).
    """

    floor: int
    dir: Optional[str] = None
    open: bool = True


class StopTime(NamedTuple):
    arrive: int
    depart: int


def as_stop(value) -> Stop:
    if isinstance(value, Stop):
        return value
    if isinstance(value, int) and not isinstance(value, bool):
        return Stop(value)
    if isinstance(value, tuple):
        return Stop(*value)
    raise TypeError(f"cannot interpret {value!r} as a Stop")


@dataclass
class CarState:
    pos: int                       # position in units
    motion: int = 0                # +1 up, -1 down, 0 halted
    target: Optional[int] = None   # floor of the current move_to
    door_rem: int = 0              # > 0 while the doors are open
    indicator: Optional[str] = None

    def copy(self) -> "CarState":
        return replace(self)


# --------------------------------------------------------------------------- queries


def floor_at(car: CarState, tm: TimeModel) -> Optional[int]:
    """Floor the car is at (or passing), or None between floors."""
    if car.pos % tm.T_floor == 0:
        return car.pos // tm.T_floor + 1
    return None


def position(car: CarState, tm: TimeModel) -> float:
    return car.pos / tm.T_floor + 1


def is_halted(car: CarState) -> bool:
    return car.motion == 0


def is_open(car: CarState) -> bool:
    return car.door_rem > 0


def is_idle(car: CarState) -> bool:
    return car.motion == 0 and car.door_rem == 0 and car.target is None


def state_name(car: CarState) -> str:
    if car.door_rem > 0:
        return "open"
    if car.motion != 0 or car.target is not None:
        return "moving"
    return "idle"


def motion_name(car: CarState) -> Optional[str]:
    return UP if car.motion > 0 else DOWN if car.motion < 0 else None


def next_stoppable_floor(car: CarState, tm: TimeModel) -> int:
    """Nearest floor where the car can halt if commanded now."""
    if car.motion > 0:
        return car.pos // tm.T_floor + 2
    if car.motion < 0:
        return (car.pos - 1) // tm.T_floor + 1
    return car.pos // tm.T_floor + 1


def reachable_ahead(car: CarState, floor: int, tm: TimeModel) -> bool:
    return car.motion != 0 and (tm.units(floor) - car.pos) * car.motion > 0


def can_stop_at(car: CarState, floor: int, tm: TimeModel) -> bool:
    return car.motion == 0 or reachable_ahead(car, floor, tm)


# --------------------------------------------------------------------------- commands


def apply_move_to(car: CarState, floor: int, tm: TimeModel) -> None:
    if car.motion == 0 and tm.units(floor) == car.pos:
        car.target = None
    else:
        car.target = floor


def apply_stop(car: CarState, tm: TimeModel) -> None:
    apply_move_to(car, next_stoppable_floor(car, tm), tm)


def apply_open(car: CarState, direction: Optional[str], tm: TimeModel) -> bool:
    """Open (or reopen) the doors. Returns True if they were closed before."""
    was_closed = car.door_rem == 0
    car.door_rem = tm.T_stop
    car.indicator = direction
    return was_closed


class StepResult(NamedTuple):
    moved: int = 0            # units moved this tick
    started: bool = False     # started moving from a halt
    reached: bool = False     # reached its target and halted
    doors_closed: bool = False


def advance(car: CarState, tm: TimeModel) -> StepResult:
    """Advance one car by one tick."""
    if car.door_rem > 0:
        car.door_rem -= 1
        if car.door_rem == 0:
            car.indicator = None
            return StepResult(doors_closed=True)
        return StepResult()

    started = False
    if car.motion == 0:
        if car.target is None:
            return StepResult()
        goal = tm.units(car.target)
        car.motion = 1 if goal > car.pos else -1
        started = True
    elif car.target is not None and reachable_ahead(car, car.target, tm):
        goal = tm.units(car.target)
    else:
        # Turnaround (target behind) or stop(): halt at the next stoppable floor.
        goal = tm.units(next_stoppable_floor(car, tm))

    car.pos += car.motion
    reached = False
    if car.pos == goal:
        car.motion = 0
        if car.target is not None and tm.units(car.target) == car.pos:
            car.target = None
            reached = True
    return StepResult(moved=1, started=started, reached=reached)


# --------------------------------------------------------------------------- routes

_NOTSET = object()


def take_group(stops: Sequence[Stop], start: int, floor: int,
               doors_open: bool, indicator: Optional[str]):
    """Stops from ``start`` at ``floor`` that one opening can serve.

    Returns ``(end, needs_open, open_dir)``. ``end == start`` means the first
    stop needs a lamp that conflicts with the doors that are open now; callers
    then retry with ``doors_open=False`` (a reopen).
    """
    chosen = indicator if doors_open else _NOTSET
    any_open = False
    end = start
    while end < len(stops) and stops[end].floor == floor:
        s = stops[end]
        if s.open:
            if s.dir is not None:
                if chosen is _NOTSET or chosen is None:
                    chosen = s.dir
                elif s.dir != chosen:
                    break
            any_open = True
        end += 1
    open_dir = None if chosen is _NOTSET else chosen
    needs_open = (open_dir != indicator) if doors_open else any_open
    return end, needs_open, open_dir


def route_times(car: CarState, stops: Sequence, now: int, tm: TimeModel) -> list:
    """Arrival and departure tick of each stop, as RoutePlan would drive the car."""
    stops = [as_stop(s) for s in stops]
    c = car.copy()
    t = now
    out: list = [None] * len(stops)
    i = 0
    while i < len(stops):
        f = stops[i].floor
        fu = tm.units(f)

        if c.motion != 0:                        # first leg of a moving car
            if reachable_ahead(c, f, tm):
                t += abs(fu - c.pos)
            else:
                h = tm.units(next_stoppable_floor(c, tm))
                t += abs(h - c.pos) + abs(fu - h)
            c.pos, c.motion = fu, 0
            continue

        if c.pos != fu:                          # leave (after the doors close) and travel
            if c.door_rem > 0:
                t += c.door_rem
                c.door_rem, c.indicator = 0, None
            t += abs(fu - c.pos)
            c.pos = fu
            continue

        end, needs_open, d = take_group(stops, i, f, c.door_rem > 0, c.indicator)
        if end == i:                             # conflicting lamp: reopen now
            end, needs_open, d = take_group(stops, i, f, False, None)
        if needs_open:
            c.door_rem, c.indicator = tm.T_stop, d
        times = StopTime(t, t + c.door_rem)
        for k in range(i, end):
            out[k] = times
        i = end
        if needs_open and i < len(stops) and stops[i].floor == f:
            # RoutePlan handles the next group at this floor one tick later.
            t += 1
            c.door_rem -= 1
            if c.door_rem == 0:
                c.indicator = None
    return out
