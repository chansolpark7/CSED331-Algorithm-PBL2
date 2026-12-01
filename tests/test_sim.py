import random

import pytest

from algorithms.fifo import Fifo
from elevsim import DOWN, UP, Algorithm, RoutePlan, RunResult, Stop, run
from elevsim.generate import generate
from elevsim.scenario import Scenario


def example(**overrides):
    data = {
        "name": "example", "num_floors": 10, "num_elevators": 2, "start_floors": [1, 1],
        "time_model": {"T_floor": 1, "T_stop": 2}, "max_time": 1000,
        "requests": [[0, 5, 1, 1], [1, 3, 8, 1], [2, 5, 9, 1], [3, 6, 2, 1]],
    }
    data.update(overrides)
    return data


# --------------------------------------------------------------------------- FIFO


def test_fifo_matches_worked_example():
    """Timeline of docs/fifo.md section 8."""
    result = run(Fifo, example())
    assert result.end_reason == "done"
    got = [(p["board"], p["alight"], p["car"]) for p in result.passengers]
    assert got == [(4, 10, 0), (3, 10, 1), (15, 21, 1), (17, 23, 0)]
    m = result.metrics()
    assert m["wait_mean"] == pytest.approx((4 + 2 + 13 + 14) / 4)
    assert m["undelivered"] == 0
    assert result.stop_sequences() == [
        [[4, 5, DOWN], [10, 1, None], [17, 6, DOWN], [23, 2, None]],
        [[3, 3, UP], [10, 8, None], [15, 5, UP], [21, 9, None]],
    ]


@pytest.mark.parametrize("pattern", ["uniform", "up_peak", "down_peak", "lunch"])
def test_fifo_delivers_everyone(pattern):
    sc = generate(30, 2, duration=600, rate=0.03, pattern=pattern, seed=3, max_group=3)
    result = run(Fifo, sc, record=False)
    assert result.end_reason == "done"
    assert result.metrics()["undelivered"] == 0
    for p in result.passengers:
        assert p["t"] <= p["board"] < p["alight"]


# --------------------------------------------------------------------------- route timing


class RouteProbe(Algorithm):
    """Random warm-up commands, then a random route followed with RoutePlan."""

    def __init__(self, seed, num_floors):
        self.rng = random.Random(seed)
        self.n = num_floors
        self.start = self.rng.randint(0, 12)
        self.plan = RoutePlan(0)
        self.predicted = None
        self.idle_ticks = []

    def random_dir(self, floor):
        options = [None] + ([UP] if floor < self.n else []) + ([DOWN] if floor > 1 else [])
        return self.rng.choice(options)

    def on_tick(self, ctx):
        e = ctx.elevators[0]
        if e.is_idle:
            self.idle_ticks.append(ctx.time)
        if self.predicted is None:
            if ctx.time < self.start:
                if self.rng.random() < 0.4:
                    e.move_to(self.rng.randint(1, self.n))
                if e.is_halted and self.rng.random() < 0.3:
                    e.open(self.random_dir(e.floor))
                return
            stops, floor = [], e.floor or e.next_stoppable_floor()
            for _ in range(self.rng.randint(1, 6)):
                if self.rng.random() > 0.3:
                    floor = self.rng.randint(1, self.n)
                is_open = self.rng.random() < 0.8
                stops.append(Stop(floor, self.random_dir(floor) if is_open else None, is_open))
            self.plan.set(stops)
            self.predicted = e.route_times(stops)
        self.plan.update(ctx)


@pytest.mark.parametrize("seed", range(300))
def test_route_times_match_simulation(seed):
    rng = random.Random(seed)
    n = 12
    sc = Scenario(name="probe", num_floors=n, num_elevators=1, start_floors=[rng.randint(1, n)],
                  requests=[(10_000, 1, 2, 1)], max_time=600)
    sc.time_model = type(sc.time_model)(T_floor=rng.randint(1, 3), T_stop=rng.randint(1, 3))
    probe = RouteProbe(seed, n)
    result = run(lambda: probe, sc, record=False)
    assert result.end_reason == "max_time"

    assert len(probe.plan.served) == len(probe.predicted), "route did not finish"
    actual = [t for t, _ in probe.plan.served]
    assert actual == [st.arrive for st in probe.predicted]

    last, served_at = probe.predicted[-1], actual[-1]
    if last.depart > last.arrive:      # doors were open at the last stop: idle once they close
        assert min(t for t in probe.idle_ticks if t > served_at) == last.depart
    else:
        assert last.depart == served_at


def test_eta_turnaround_and_doors():
    seen = {}

    class Check(Algorithm):
        def on_tick(self, ctx):
            e = ctx.elevators[0]
            if ctx.time == 0:
                e.move_to(8)
            if ctx.time == 3:                         # at floor 4, moving up
                seen["passing"] = (e.floor, e.can_stop_at(4), e.can_stop_at(5), e.next_stoppable_floor())
                seen["eta3"] = e.eta(3)               # turnaround via 5: 1 + 2
                seen["eta8"] = e.eta(8)

    sc = Scenario(name="t", num_floors=10, num_elevators=1, requests=[(1000, 1, 2, 1)], max_time=20)
    run(Check, sc, record=False)
    assert seen["passing"] == (4, False, True, 5)
    assert seen["eta3"] == 3 + 1 + 2
    assert seen["eta8"] == 3 + 4


# --------------------------------------------------------------------------- simulator rules


def test_open_while_moving_is_rejected():
    errors = []

    class Bad(Algorithm):
        def on_tick(self, ctx):
            e = ctx.elevators[0]
            if ctx.time == 0:
                e.move_to(5)
            if ctx.time == 2:
                e.open(UP)

        def on_command_error(self, ctx, elev, command, reason):
            errors.append((ctx.time, command["cmd"], reason))

    sc = Scenario(name="t", num_floors=10, num_elevators=1, requests=[(1000, 1, 2, 1)], max_time=10)
    run(Bad, sc, record=False)
    assert errors == [(3, "open", "car is moving")]


def test_second_arrival_is_invisible_and_boards_with_open_doors():
    hall_events = []

    class Watch(Algorithm):
        def on_hall_call(self, ctx, floor, dir):
            hall_events.append((ctx.time, floor, dir))

        def on_tick(self, ctx):
            e = ctx.elevators[0]
            if ctx.time == 5:
                e.move_to(3)
            if ctx.time == 7:
                e.open(UP)
                e.move_to(6)
            if e.is_idle and e.car_calls:
                e.move_to(min(e.car_calls))
                if e.floor in e.car_calls:
                    e.open(None)

    # Two people at floor 3 going up (t=0 and t=2); a third arrives while the doors are open (t=8).
    sc = Scenario(name="t", num_floors=10, num_elevators=1,
                  requests=[(0, 3, 6, 1), (2, 3, 6, 1), (8, 3, 6, 1)], max_time=100)
    result = run(Watch, sc)
    assert hall_events == [(0, 3, UP)]                 # one button press only
    assert [p["board"] for p in result.passengers] == [7, 7, 8]
    assert result.end_reason == "done"


def test_algorithm_error_is_reported():
    class Crash(Algorithm):
        def on_tick(self, ctx):
            if ctx.time == 3:
                raise RuntimeError("boom")

    result = run(Crash, example())
    assert result.end_reason == "algorithm_error"
    assert "boom" in result.error


# --------------------------------------------------------------------------- I/O


def test_save_and_load_roundtrip(tmp_path):
    result = run(Fifo, example())
    path = result.save(tmp_path / "r.json")
    loaded = RunResult.load(path)
    assert loaded.passengers == result.passengers
    assert len(loaded.frames) == len(result.frames)
    assert loaded.metrics() == result.metrics()


@pytest.mark.parametrize("bad", [
    {"requests": [[0, 3, 3, 1]]},
    {"requests": [[0, 0, 3, 1]]},
    {"requests": [[-1, 2, 3, 1]]},
    {"start_floors": [1]},
    {"time_model": {"T_floor": 1, "T_stop": 0}},
])
def test_invalid_scenarios(bad):
    with pytest.raises(ValueError):
        Scenario.from_dict(example(**bad))
