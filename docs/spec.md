# Elevator Simulator & Grader Specification

*Algorithm PBL2 Team 1. Draft v0.3*

This document defines the shared simulator, the interface that scheduling algorithms implement, the grader and the
replay viewer. Every algorithm (FIFO, SCAN, LOOK, ours) runs on the same simulator with the same input, so the results
can be compared directly. Everything is written in Python and runs in a single process.

## 1. Goals and principles

1. **Algorithms are swappable.** Every algorithm is a Python class that implements the `Algorithm` interface. No
   simulator code changes when an algorithm is added or replaced.
2. **Algorithms see only what a real elevator controller sees:** lit buttons and car status. They never see passengers,
   the number of people waiting, or future requests.
3. **The simulator owns time and physics.** Algorithms give only three primitive commands: move, open the doors, stop.
4. **The simulation can become more accurate without changing algorithms.** Algorithms ask helpers for times and
   reachability instead of computing them from physics parameters. Helpers and the simulator share one physics module.
5. **Keep the first version minimal.** No capacity, no acceleration, fixed door time. These can be added later
   (Section 11).

## 2. Architecture

```text
scenario.json ──▶ run(AlgorithmClass, scenario) ──▶ RunResult ──▶ .metrics()  (grader)
                        │                                 └──▶ .save("x.json") ──▶ viewer.html (replay)
                        ▼
                  Simulator ──calls──▶ Algorithm (callbacks + ctx + helpers)
```

| Component | Responsibility |
|---|---|
| Simulator | Time, elevator motion, doors, passengers, buttons, recording. Calls the algorithm every tick |
| `Algorithm` interface | The contract every algorithm implements: callbacks, the `ctx` view, commands, helpers |
| `RoutePlan` | Optional utility that turns a list of stops into commands |
| `RunResult` | Everything about one run: passengers, per-tick frames, statistics. Can be saved and loaded |
| Grader | Computes metrics from `RunResult`s and compares them |
| Viewer | Static HTML page that replays a saved `RunResult` like a video |

Repository layout:

```text
elevsim/
  physics.py      # time model, car motion, route timing: shared by the simulator and the helpers
  simulator.py    # simulation engine (passengers, buttons, events, recording)
  algorithm.py    # Algorithm base class, Context, ElevatorView, Stop, constants
  route.py        # RoutePlan utility
  scenario.py     # scenario loading and validation
  result.py       # RunResult (save / load)
  runner.py       # run() (import it as `from elevsim import run`)
  run.py          # command line entry point (python -m elevsim.run)
  grader.py       # metrics and comparison
  generate.py     # random scenario generator
algorithms/       # one module per algorithm (fifo.py, scan.py, look.py, ours.py)
scenarios/        # scenario JSON files
runs/             # saved results (not committed)
viewer/viewer.html
tests/
docs/
```

## 3. Input: scenario file

```json
{
  "name": "exam-peak-01",
  "num_floors": 100,
  "num_elevators": 2,
  "start_floors": [1, 1],
  "time_model": { "T_floor": 1, "T_stop": 2 },
  "max_time": 20000,
  "seed": 0,
  "requests": [
    [0, 5, 1, 1],
    [1, 3, 8, 2]
  ]
}
```

- `requests` uses the team format `R_i = (t_i, s_i, d_i, n_i)`:
  - `t_i`: call time (integer tick, ≥ 0)
  - `s_i`: departure floor
  - `d_i`: destination floor
  - `n_i`: number of people (≥ 1, optional, default 1). The simulator expands a request into `n_i` passengers with the
    same `t`, `s`, `d`.
- Floors are numbered **1 to `num_floors`**.
- Validation: `1 ≤ s, d ≤ num_floors`, `s ≠ d`, `n ≥ 1`, `t ≥ 0`, `T_floor ≥ 1`, `T_stop ≥ 1`. Invalid input raises an
  error before the run starts.
- Requests are processed in order of `t`, and in file order when `t` is the same.
- Defaults: `start_floors` all 1, `time_model` as below, `max_time` = last request time + 10000, `seed` 0.
- `max_time`: the simulation stops at this tick even if passengers remain. They count as unserved.
- `seed`: seeds `ctx.rng` (Section 7.2), so algorithms that use randomness are reproducible.

## 4. Simulation model

### 4.1 Time

Time advances in integer **ticks**. One tick has no fixed real-world unit. All durations below are in ticks.

| Parameter | Default | Meaning |
|---|---|---|
| `T_floor` | 1 | Ticks to move one floor |
| `T_stop` | 2 | Ticks the doors stay open each time they are opened (doors and boarding together, independent of how many people) |

There is no acceleration and no difference between moving up and down. Starting and halting take no time.

### 4.2 Elevator state

| State | Meaning |
|---|---|
| `idle` | Halted at a floor, doors closed, no movement target |
| `moving` | Has a movement target (it may be halted for one tick during a turnaround or right after the doors close) |
| `open` | Halted at a floor with the doors open |

Each elevator also has:

- `position`: current position in floors (a float; always an integer while `T_floor = 1`)
- `floor`: the floor it is at or passing, or `None` between floors
- `motion`: `UP`, `DOWN` or `None` (halted)
- `target`: the floor of the current `move_to`, or `None`
- `indicator`: the direction lamp while the doors are open (`UP`, `DOWN` or `None`)
- `car_calls`: set of floors whose buttons are lit inside the car

### 4.3 Commands

There are three primitive commands.

| Command | Effect | Allowed when |
|---|---|---|
| `move_to(floor)` | Travel to `floor` and halt there **with the doors closed**. The car then becomes `idle`. | Always |
| `open(dir)` | Open the doors at the current floor now and light the lamp `dir` (`UP`, `DOWN` or `None`). The doors stay open for `T_stop` ticks. | Car halted (`idle`, `open`, or halted during `moving`) |
| `stop()` | Halt at the next stoppable floor and become `idle`. Same as `move_to(next_stoppable_floor())` | Always |

`move_to` details:

- Moving car, target **reachable ahead** (strictly ahead in the direction of motion): it continues and halts there.
- Moving car, target **behind or at the floor it is passing**: **turnaround.** The car halts at its next stoppable floor
  (doors stay closed, no extra time), then travels to the target.
- Doors open: the target is set, and the car leaves when the doors close. Doors are never cut short.
- Halted at `floor` already: the target is cleared and the car becomes `idle` (or stays `open`).

`open` details:

- Doors closed: they open at the current tick. This counts as one **stop** in the metrics.
- Doors already open: the lamp switches to `dir`, passengers for the new direction board, and the doors stay open for
  `T_stop` ticks from now (a reopen; not counted as a new stop). Calling `open` every tick holds the doors open.
- `dir = UP` on the top floor and `dir = DOWN` on floor 1 are invalid.

Per tick and per elevator, the last movement command (`move_to` / `stop`) and the last `open` win. `open` is applied
before the movement command, so `open(UP)` followed by `move_to(20)` in the same tick means "open here, then go to 20
when the doors close". Commands are **idempotent**: repeating the same `move_to` every tick has no extra effect.
(Repeating `open` holds the doors, as above.)

Invalid commands (floor out of range, invalid `dir`, `open` while moving) are rejected and reported with a
`command_error` event in the next tick. The elevator keeps its previous state.

### 4.4 Stoppable floors

A moving car **cannot halt at the floor it is currently passing.** In the current time model, the next stoppable floor
of a moving car is the next floor ahead in its direction of motion. A halted car can go to any floor.

Algorithms must use the helpers `next_stoppable_floor()` and `can_stop_at()` instead of computing this themselves. When
braking distance is added later, only the helpers change.

### 4.5 Opening the doors

When a car opens its doors at floor `f` with lamp `dir`:

1. The state becomes `open`. An `opened` event is emitted.
2. Passengers whose destination is `f` get off. The car button for `f` turns off (`car_call_off`).
3. If `dir` is not `None`: every passenger waiting at `f` to go in direction `dir` boards. The hall button `(f, dir)`
   turns off (`hall_call_off`). Each boarding passenger presses their destination button. Buttons that turn on emit
   `car_call_on`, in boarding order.
4. While the doors stay open, new passengers arriving at `f` who want to go `dir` board directly without pressing the
   hall button.
5. When the doors close, the car leaves toward its target, or becomes `idle` (`idle` event) if it has none.

If two cars are open at the same floor with the same lamp, arriving passengers board the car with the lower id.

### 4.6 Passengers (hidden from algorithms)

1. A passenger appears at `s` at time `t`.
2. If a car is open at `s` with a matching lamp, they board at once (4.5, step 4).
3. Otherwise they press the hall button for their direction. If that button is already lit, nothing visible happens.
4. They wait until a car opens at `s` with a matching lamp, then board and press `d` inside the car.
5. They get off when the car opens at `d` (any lamp).

Passengers never give up and never switch cars.

### 4.7 Order of operations in one tick

For each tick `t = 0, 1, 2, …`:

1. **Arrivals:** passengers with `t_i = t` appear (4.6).
2. **Decide:** the simulator builds `ctx` for time `t` and calls the algorithm: one callback per event since the
   previous tick, in event order, then `on_tick`. Commands issued during these calls are collected.
3. **Apply:** the simulator applies the commands. Doors opened now open at time `t`.
4. **Record** the frame for time `t`.
5. **Step:** every car advances from `t` to `t + 1`. A car with open doors counts down its door time and does not move.
   Otherwise it moves one floor per `T_floor` ticks toward its target. Events produced here have time `t + 1`.

Events produced in step 3 (for example `car_call_on` after boarding) have time `t` and are delivered at tick `t + 1`.

### 4.8 Termination

The run ends at the start of the first tick at which every request has appeared and every passenger has been
delivered, or when `t` reaches `max_time`.

### 4.9 Example timing

One car idle at floor 1, `T_floor = 1`, `T_stop = 2`. A passenger at floor 5 presses DOWN at `t = 0`.

| t | Position | Algorithm | State |
|---|---|---|---|
| 0 | 1 | `move_to(5)` | idle → moving |
| 1, 2, 3 | 2, 3, 4 | | moving |
| 4 | 5 | gets `idle`, calls `open(DOWN)` and `move_to(1)` | open (passenger boards, presses 1) |
| 5 | 5 | | open |
| 6 | 5 | | doors closed, leaves |
| 7 … 10 | 4 … 1 | at 10: `open(None)` | open at 10 (passenger gets off) |

Deciding at `idle` costs no time: the doors open in the same tick the car arrives.

## 5. Information visible to algorithms

| Category | Visible | Not visible |
|---|---|---|
| Configuration | `num_floors`, `num_elevators`, start floors | Physics parameters (use helpers) |
| Hall | Lit hall buttons: floor, direction, time pressed | Number of people waiting, their destinations, why a button was pressed again |
| Car | Position, floor, motion, state, lamp, target, lit car buttons | Number of riders, who is inside |
| Time | Current tick | Future requests |

Consequences:

- If a second person arrives at a floor whose button is already lit, the algorithm learns nothing.
- If a rider presses a car button that is already lit, the algorithm learns nothing.
- `n_i` (group size) and `d_i` before boarding are **not** visible. *(Open question for the team: our own algorithm
  currently relies on `n_i`. See Section 12.)*

**Enforcement.** The algorithm only receives `ctx`, which is rebuilt every tick from copies of the visible state.
Changing it has no effect on the simulation. Do not keep `ElevatorView` objects across ticks; keep elevator ids.
**Algorithms must not import or inspect simulator internals.** This is a team rule; the code does not try to prevent
deliberate access.

## 6. Events

| Event | Fields | When |
|---|---|---|
| `hall_call_on` | `floor`, `dir` | A hall button turns on |
| `hall_call_off` | `floor`, `dir` | A hall button turns off (a car opened there with that lamp) |
| `car_call_on` | `elevator`, `floor` | A car button turns on |
| `car_call_off` | `elevator`, `floor` | A car button turns off (the car opened at that floor) |
| `opened` | `elevator`, `floor`, `dir` | Doors opened or reopened (`dir` may be `None`) |
| `idle` | `elevator`, `floor` | A car becomes idle. Also emitted for every car at `t = 0` |
| `command_error` | `elevator`, `command`, `reason` | A command was rejected |

Every event has a `time`. Events are delivered in the order they happened. Events at the same moment are ordered by
elevator id.

## 7. Algorithm interface

Every algorithm subclasses `Algorithm` and overrides the callbacks it needs. `run` creates a **new instance for every
run**, so state from a previous run never leaks.

### 7.1 Callbacks

All callbacks are optional.

| Callback | Called when |
|---|---|
| `on_init(ctx)` | Once, before the first tick |
| `on_hall_call(ctx, floor, dir)` | `hall_call_on` |
| `on_hall_call_cleared(ctx, floor, dir)` | `hall_call_off` |
| `on_car_call(ctx, elev, floor)` | `car_call_on` |
| `on_car_call_cleared(ctx, elev, floor)` | `car_call_off` |
| `on_open(ctx, elev, floor, dir)` | `opened` |
| `on_idle(ctx, elev)` | `idle` |
| `on_command_error(ctx, elev, command, reason)` | `command_error` |
| `on_tick(ctx)` | Every tick, after all event callbacks of that tick |

`elev` is an `ElevatorView` of the current tick.

### 7.2 Context, state and commands

```text
ctx.time                    current tick
ctx.num_floors, ctx.num_elevators
ctx.hall_calls              list of HallCall(floor, dir, since), sorted by (since, floor)
ctx.has_hall_call(floor, dir)
ctx.elevators               list of ElevatorView
ctx.rng                     random.Random seeded from the scenario seed
ctx.debug(obj)              attach JSON-serializable debug data to this tick's frame

ElevatorView
  .id, .position, .floor, .motion, .state, .indicator, .target, .car_calls
  .is_idle, .is_moving, .is_open, .is_halted
  .move_to(floor)           commands (4.3)
  .open(dir)
  .stop()
```

Constants: `UP = "up"`, `DOWN = "down"`. `None` means no direction.

- Commands take effect after the algorithm returns (4.7, step 3). Reading `ElevatorView` right after a command still
  shows the state at the start of the tick.
- `ctx.debug` data is saved in the frame for the viewer (for example a queue or assignment table). The simulator
  ignores it.

### 7.3 Stops and route timing

A **stop** describes one planned visit:

```python
Stop(floor, dir=None, open=True)
#  open=True,  dir=UP/DOWN : open the doors with that lamp (pick up and drop off)
#  open=True,  dir=None    : open the doors without a lamp (drop off only)
#  open=False              : pass through / park, doors stay closed
```

Helpers use the same physics module as the simulator. **Algorithms must use them instead of computing times or
distances from physics parameters.**

| Helper | Returns |
|---|---|
| `elev.next_stoppable_floor()` | The nearest floor where the car could halt if commanded now (its current floor if halted) |
| `elev.can_stop_at(floor)` | Whether the car can halt at `floor` without a turnaround |
| `elev.eta(floor)` | Tick at which the car would arrive at `floor` if it were sent there directly now |
| `elev.route_times(stops)` | List of `StopTime(arrive, depart)`, one per stop (see below) |
| `ctx.travel_time(a, b)` | Ticks to travel from a halt at `a` to a halt at `b` |
| `ctx.stop_duration()` | Ticks the doors stay open after one `open` |

**`eta(floor)` definition.** The earliest tick at which the car would be halted at `floor` if it received
`move_to(floor)` now and nothing else: it includes the remaining door time and a turnaround if needed, and ignores
every other planned stop. If the car is already halted at `floor`, `eta` is `ctx.time`.

**`route_times(stops)` definition.** The arrival and departure ticks of each stop if the car, starting from its current
state now, visits the stops in order, driven exactly as `RoutePlan` drives it (7.4):

- `arrive`: tick at which the car is halted at the stop's floor (and the doors open, for an opening stop).
- `depart`: tick at which the car is halted with the doors closed, ready to leave (`arrive + T_stop` for an opening
  stop, `arrive` for a non-opening stop).
- Consecutive stops at the same floor that can be served by one opening (same lamp, or no lamp, or not opening) are
  merged and share their times. A following stop at the same floor that needs a different lamp reopens the doors one
  tick later.
- If the doors are open now and the first stop is the current floor, the open doors serve it when the lamp is
  compatible (no reopen).

`eta(f)` equals `route_times([Stop(f, open=False)])[0].arrive`. Insertion costs for ETA-based or cost-based dispatching
are computed by comparing `route_times` of a plan with and without the new stop.

### 7.4 RoutePlan utility

Many algorithms (LOOK, collective control, ETA and cost-based dispatching) keep an ordered list of stops per car.
`RoutePlan` turns that list into commands, so every algorithm drives cars the same way.

```python
from elevsim.route import RoutePlan

plan = RoutePlan(elevator_id)
plan.add(10, UP)               # append Stop(10, UP)
plan.insert(0, 4, None)        # insert Stop(4, None) at the front
plan.add(1, open=False)        # park at floor 1
plan.stops                     # current list of Stop
plan.update(ctx)               # call once per tick (normally in on_tick)
plan.served                    # history: list of (time, Stop)
```

`update(ctx)` does the following for its car:

1. If the plan is empty, do nothing.
2. If the car is halted at the first stop's floor, take the stops there that one opening can serve (as in 7.3). Open
   the doors with their lamp if any of them opens, and remove them from the plan. If a following stop is at another
   floor, issue `move_to` for it at once (the car leaves when the doors close).
3. Otherwise issue `move_to(first stop's floor)`.

`route_times(plan.stops)` predicts exactly what `update` will do, as long as `update` is called every tick and the plan
is not changed.

### 7.5 Errors

If an algorithm raises an exception, the run stops. The result records `algorithm_error` and the traceback.

### 7.6 Example

```python
from elevsim.algorithm import Algorithm, UP, DOWN
from elevsim.route import RoutePlan

class NaiveDispatcher(Algorithm):
    """Idle cars serve hall calls in press order, then drop riders off."""

    def on_init(self, ctx):
        self.plans = [RoutePlan(e.id) for e in ctx.elevators]
        self.calls = []                                  # (floor, dir) in press order

    def on_hall_call(self, ctx, floor, dir):
        self.calls.append((floor, dir))

    def on_car_call(self, ctx, elev, floor):
        self.plans[elev.id].add(floor, None)

    def on_tick(self, ctx):
        for e, plan in zip(ctx.elevators, self.plans):
            if not plan.stops and e.is_idle and self.calls:
                floor, dir = self.calls.pop(0)
                plan.add(floor, dir)
            plan.update(ctx)
```

## 8. Running

### 8.1 Python

```python
from elevsim import run, RunResult
from algorithms.fifo import Fifo

result = run(Fifo, "scenarios/example.json")   # class, or a factory returning an instance
print(result.metrics())                        # dict of metrics (Section 9)
result.save("runs/example__fifo.json")         # for the viewer or later analysis

same = RunResult.load("runs/example__fifo.json")
```

- `scenario` can be a file path, a dict, or a `Scenario` object.
- `run(..., record=False)` skips per-tick frames. Metrics still work, but the viewer needs frames. Use it for
  parameter sweeps and RL training.
- If the algorithm raises, `run` returns a result with `end_reason = "algorithm_error"` and the traceback in
  `result.error`.

### 8.2 Step-by-step use (RL)

```python
from elevsim.simulator import Simulator

sim = Simulator(scenario, agent, record=False)
while not sim.done:
    sim.step()                        # one tick, including the algorithm's callbacks
result = sim.result()
```

A training wrapper may read hidden simulator data (for example `sim.passengers`) to compute rewards. The **observation
must be built from `ctx` only**, so that the trained policy can run as a normal algorithm.

### 8.3 Command line

```text
python -m elevsim.run scenarios/example.json algorithms.fifo:Fifo [more algorithms] --out runs/
python -m elevsim.grader runs/*.json [--csv table.csv]
python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.05 --pattern uniform --seed 1 -o scenarios/u1.json
```

`elevsim.run` runs every algorithm on the scenario, prints a comparison table and saves each result as
`<out>/<scenario>__<Algorithm>.json`.

### 8.4 Result file

A saved `RunResult` is one JSON file:

| Key | Contents |
|---|---|
| `format` | `"elevsim-result"`, `version` |
| `scenario` | The full scenario |
| `algorithm` | Algorithm name |
| `end_reason`, `error`, `final_time` | How the run ended (`done`, `max_time`, `algorithm_error`) |
| `passengers` | One record per passenger: `id, t, s, d, board, alight, car` |
| `elevator_stats` | Per car: floors travelled, stops, reversals |
| `stop_log` | Per car: `[time, floor, dir]` for every door opening |
| `metrics` | Metrics at save time (for convenience) |
| `frames` | One per tick (if recorded): cars, hall calls, waiting counts, events, commands, debug |

## 9. Grader

### 9.1 Per-passenger metrics (in ticks)

| Metric | Definition |
|---|---|
| Wait time | `board − t` |
| Ride time | `alight − board` |
| Journey time | `alight − t` |

Each is reported as mean, median, 95th percentile and maximum, over **delivered passengers**. The grader also reports
the **long-wait ratio**: the share of delivered passengers whose wait exceeds a threshold (default 60 ticks).
Undelivered passengers are reported separately; a run with any of them should not be ranked on time metrics alone.

### 9.2 System metrics

| Metric | Definition |
|---|---|
| Delivered / undelivered | Passengers delivered / not delivered by the end |
| Makespan | Time of the last drop-off |
| Floors travelled | Total floors moved by all cars (energy proxy) |
| Stops | Total door openings from closed (energy and wear proxy) |
| Reversals | Times a car starts moving opposite to its previous travel direction |

### 9.3 Output

- A comparison table (one row per run) printed to the console and optionally saved as CSV.
- The **stop sequence** of each elevator, `[(time, floor, dir), …]` (`stop_log`). This is the "array of scheduled
  results" from the team's original format.
- Scenario-specific score functions (e.g. weighting wait time against energy) are not fixed yet. They will be added once
  the team defines them.

## 10. Viewer

`viewer/viewer.html` is a static page with embedded JavaScript. It needs no server and no installation.

1. Open the file in a browser.
2. Drag a saved result file onto the page (or use the file button).
3. Play it like a video: play/pause, step, speed, timeline scrubbing.

It shows the building (floors, hall buttons, number of people waiting), each car (position, doors, lamp, riders, car
buttons), the events and commands of the current tick, the algorithm's debug data, and the run's metrics. Waiting and
rider counts are hidden from algorithms but shown in the viewer.

## 11. Planned extensions (algorithms do not change)

| Extension | Where it changes |
|---|---|
| Capacity: passengers who don't fit stay and press the button again after the car leaves | Simulator only. Algorithms still don't see the load |
| Acceleration and braking distance | `physics.py` (simulator and helpers) |
| Boarding time per passenger | Simulator only |
| Scenario generators for exam, non-exam and event days | `generate.py` |

## 12. Open questions

1. **Information for our own algorithm:** it uses `n_i`, which this spec hides. Options: (a) all algorithms use button
   information only, or (b) an optional information mode (e.g. destination or group size visible at the hall), with
   results from different modes clearly labelled.
2. Default values of `T_floor` and `T_stop`, and the long-wait threshold.
3. Start floors of the elevators (default: all at floor 1).
4. Scenario-specific score functions.
