"""Simulation engine (spec section 4).

The simulator owns time, cars, doors, buttons and passengers. It calls the
algorithm once per tick through a freshly built :class:`Context`.
"""

from __future__ import annotations

import random
import traceback
from typing import Dict, List, Optional, Tuple

from . import physics
from .algorithm import Algorithm, Context, HallCall
from .physics import DIRECTIONS, DOWN, UP, CarState
from .scenario import Scenario, load_scenario


class Passenger:
    __slots__ = ("id", "t", "s", "d", "board", "alight", "car")

    def __init__(self, pid: int, t: int, s: int, d: int):
        self.id, self.t, self.s, self.d = pid, t, s, d
        self.board: Optional[int] = None
        self.alight: Optional[int] = None
        self.car: Optional[int] = None

    @property
    def dir(self) -> str:
        return UP if self.d > self.s else DOWN

    def to_dict(self) -> dict:
        return {"id": self.id, "t": self.t, "s": self.s, "d": self.d,
                "board": self.board, "alight": self.alight, "car": self.car}


class Simulator:
    def __init__(self, scenario, algorithm: Algorithm, record: bool = True):
        self.scenario: Scenario = load_scenario(scenario)
        sc = self.scenario
        self.tm = sc.time_model
        self.algorithm = algorithm
        self.record = record

        self.time = 0
        self.done = False
        self.end_reason: Optional[str] = None
        self.error: Optional[str] = None

        self.cars = [CarState(pos=self.tm.units(f)) for f in sc.start_floors]
        self.car_calls: List[Dict[int, int]] = [{} for _ in self.cars]       # floor -> time pressed
        self.riders: List[List[Passenger]] = [[] for _ in self.cars]
        self.hall_calls: Dict[Tuple[int, str], int] = {}                    # (floor, dir) -> since
        self.waiting: Dict[Tuple[int, str], List[Passenger]] = {}

        self.passengers: List[Passenger] = []
        for r in sc.requests:
            for _ in range(r.n):
                self.passengers.append(Passenger(len(self.passengers), r.t, r.s, r.d))
        self._next_passenger = 0
        self._delivered = 0

        self.stats = [{"floors_travelled": 0.0, "stops": 0, "reversals": 0} for _ in self.cars]
        self._last_dir = [0 for _ in self.cars]
        self.stop_log: List[list] = [[] for _ in self.cars]
        self.frames: Optional[list] = [] if record else None

        self._rng = random.Random(sc.seed)
        self._pending: list = []        # events not yet delivered to the algorithm
        self._frame_events: list = []   # events of the frame being built
        for i in range(len(self.cars)):
            self._emit(0, "idle", elevator=i, floor=sc.start_floors[i])

    # ------------------------------------------------------------------ main loop

    def run(self):
        while not self.done:
            self.step()
        return self.result()

    def step(self) -> None:
        """Advance one tick (spec 4.7)."""
        if self.done:
            return
        t = self.time
        if self._next_passenger == len(self.passengers) and self._delivered == len(self.passengers):
            self._finish("done")
            return
        if t >= self.scenario.max_time:
            self._finish("max_time")
            return

        # 1. arrivals
        while self._next_passenger < len(self.passengers) and self.passengers[self._next_passenger].t <= t:
            self._appear(self.passengers[self._next_passenger])
            self._next_passenger += 1

        # 2. decide
        ctx = self._build_context()
        try:
            self._decide(ctx)
        except Exception:
            self.error = traceback.format_exc()
            self._finish("algorithm_error")
            return

        # 3. apply
        applied = self._apply(ctx._commands)

        # 4. record
        if self.record:
            self.frames.append(self._frame(applied, ctx._debug))
        self._frame_events = []

        # 5. step
        for i, car in enumerate(self.cars):
            was_idle = physics.is_idle(car)
            res = physics.advance(car, self.tm)
            if res.moved:
                self.stats[i]["floors_travelled"] += res.moved / self.tm.T_floor
            if res.started:
                if self._last_dir[i] == -car.motion:
                    self.stats[i]["reversals"] += 1
                self._last_dir[i] = car.motion
            if physics.is_idle(car) and not was_idle:
                self._emit(t + 1, "idle", elevator=i, floor=physics.floor_at(car, self.tm))
        self.time = t + 1

    def result(self):
        from .result import RunResult
        return RunResult(
            scenario=self.scenario.to_dict(),
            algorithm=_algorithm_name(self.algorithm),
            end_reason=self.end_reason,
            error=self.error,
            final_time=self.time,
            passengers=[p.to_dict() for p in self.passengers],
            elevator_stats=[dict(s) for s in self.stats],
            stop_log=[list(log) for log in self.stop_log],
            frames=self.frames,
        )

    # ------------------------------------------------------------------ internals

    def _finish(self, reason: str) -> None:
        self.done = True
        self.end_reason = reason

    def _emit(self, time: int, kind: str, **fields) -> None:
        event = {"time": time, "type": kind, **fields}
        self._pending.append(event)
        self._frame_events.append(event)

    def _appear(self, p: Passenger) -> None:
        key = (p.s, p.dir)
        for i, car in enumerate(self.cars):
            if car.door_rem > 0 and car.indicator == p.dir and physics.floor_at(car, self.tm) == p.s:
                self._board(i, p)
                return
        self.waiting.setdefault(key, []).append(p)
        if key not in self.hall_calls:
            self.hall_calls[key] = self.time
            self._emit(self.time, "hall_call_on", floor=p.s, dir=p.dir)

    def _board(self, i: int, p: Passenger) -> None:
        p.board, p.car = self.time, i
        self.riders[i].append(p)
        if p.d not in self.car_calls[i]:
            self.car_calls[i][p.d] = self.time
            self._emit(self.time, "car_call_on", elevator=i, floor=p.d)

    def _build_context(self) -> Context:
        halls = sorted((HallCall(f, d, since) for (f, d), since in self.hall_calls.items()),
                       key=lambda h: (h.since, h.floor, h.dir))
        return Context(
            time=self.time,
            num_floors=self.scenario.num_floors,
            cars=[c.copy() for c in self.cars],
            car_calls=[list(calls) for calls in self.car_calls],
            hall_calls=halls,
            tm=self.tm,
            rng=self._rng,
        )

    def _decide(self, ctx: Context) -> None:
        events, self._pending = self._pending, []
        alg = self.algorithm
        if self.time == 0:
            alg.on_init(ctx)
        for ev in events:
            kind = ev["type"]
            if kind == "hall_call_on":
                alg.on_hall_call(ctx, ev["floor"], ev["dir"])
            elif kind == "hall_call_off":
                alg.on_hall_call_cleared(ctx, ev["floor"], ev["dir"])
            elif kind == "car_call_on":
                alg.on_car_call(ctx, ctx.elevators[ev["elevator"]], ev["floor"])
            elif kind == "car_call_off":
                alg.on_car_call_cleared(ctx, ctx.elevators[ev["elevator"]], ev["floor"])
            elif kind == "opened":
                alg.on_open(ctx, ctx.elevators[ev["elevator"]], ev["floor"], ev["dir"])
            elif kind == "idle":
                alg.on_idle(ctx, ctx.elevators[ev["elevator"]])
            elif kind == "command_error":
                alg.on_command_error(ctx, ctx.elevators[ev["elevator"]], ev["command"], ev["reason"])
        alg.on_tick(ctx)

    def _apply(self, commands: list) -> list:
        """Apply this tick's commands; returns the commands as recorded in the frame."""
        n = len(self.cars)
        opens: Dict[int, tuple] = {}
        moves: Dict[int, tuple] = {}
        recorded = []
        for elevator, kind, arg in commands:
            cmd = {"elevator": elevator, "cmd": kind}
            if kind == "move_to":
                cmd["floor"] = arg
            elif kind == "open":
                cmd["dir"] = arg
            recorded.append(cmd)
            (opens if kind == "open" else moves)[elevator] = (kind, arg, cmd)

        was_idle = [physics.is_idle(c) for c in self.cars]
        for i in range(n):
            if i in opens:
                _, direction, cmd = opens[i]
                reason = self._check_open(i, direction)
                if reason:
                    self._emit(self.time, "command_error", elevator=i, command=cmd, reason=reason)
                else:
                    self._open(i, direction)
            if i in moves:
                kind, floor, cmd = moves[i]
                if kind == "stop":
                    physics.apply_stop(self.cars[i], self.tm)
                elif not (_is_int(floor) and 1 <= floor <= self.scenario.num_floors):
                    self._emit(self.time, "command_error", elevator=i, command=cmd,
                               reason=f"floor {floor!r} out of range")
                else:
                    physics.apply_move_to(self.cars[i], floor, self.tm)
        for i, car in enumerate(self.cars):
            if physics.is_idle(car) and not was_idle[i]:
                self._emit(self.time, "idle", elevator=i, floor=physics.floor_at(car, self.tm))
        return recorded

    def _check_open(self, i: int, direction) -> Optional[str]:
        car = self.cars[i]
        if direction is not None and direction not in DIRECTIONS:
            return f"invalid dir {direction!r}"
        if car.motion != 0:
            return "car is moving"
        floor = physics.floor_at(car, self.tm)
        if direction == UP and floor == self.scenario.num_floors:
            return "cannot serve UP on the top floor"
        if direction == DOWN and floor == 1:
            return "cannot serve DOWN on floor 1"
        return None

    def _open(self, i: int, direction) -> None:
        car = self.cars[i]
        t = self.time
        floor = physics.floor_at(car, self.tm)
        was_closed = physics.apply_open(car, direction, self.tm)
        self._emit(t, "opened", elevator=i, floor=floor, dir=direction)
        self.stop_log[i].append([t, floor, direction])
        if was_closed:
            self.stats[i]["stops"] += 1
            staying = []
            for p in self.riders[i]:
                if p.d == floor:
                    p.alight = t
                    self._delivered += 1
                else:
                    staying.append(p)
            self.riders[i] = staying
            if floor in self.car_calls[i]:
                del self.car_calls[i][floor]
                self._emit(t, "car_call_off", elevator=i, floor=floor)
        if direction is not None:
            key = (floor, direction)
            for p in self.waiting.pop(key, []):
                self._board(i, p)
            if key in self.hall_calls:
                del self.hall_calls[key]
                self._emit(t, "hall_call_off", floor=floor, dir=direction)

    def _frame(self, commands: list, debug) -> dict:
        tm = self.tm
        cars = []
        for i, c in enumerate(self.cars):
            cars.append({
                "pos": round(physics.position(c, tm), 4),
                "motion": physics.motion_name(c),
                "state": physics.state_name(c),
                "ind": c.indicator,
                "target": c.target,
                "calls": sorted(self.car_calls[i]),
                "riders": len(self.riders[i]),
            })
        frame = {
            "t": self.time,
            "cars": cars,
            "hall": [[f, d, s] for (f, d), s in sorted(self.hall_calls.items())],
            "waiting": [[f, d, len(ps)] for (f, d), ps in sorted(self.waiting.items()) if ps],
            "events": self._frame_events,
            "commands": commands,
        }
        if debug is not None:
            frame["debug"] = debug
        return frame


def _algorithm_name(alg) -> str:
    return getattr(alg, "name", None) or type(alg).__name__


def _is_int(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool)
