# Elevator Scheduling — Algorithm PBL2 Team 1

Shared simulator, algorithm interface, grader and replay viewer. The full specification is in
[docs/spec.md](docs/spec.md).

Requires Python 3.9+ and no packages (pytest only for the tests).

## Write an algorithm

Create `algorithms/<name>.py` with a subclass of `Algorithm` (see spec section 7 and
[algorithms/fifo.py](algorithms/fifo.py)):

```python
from elevsim import Algorithm, RoutePlan, UP, DOWN

class MyAlgo(Algorithm):
    def on_init(self, ctx): ...
    def on_hall_call(self, ctx, floor, dir): ...
    def on_tick(self, ctx): ...
```

Rules: use only `ctx` (never simulator internals), and use the helpers (`eta`, `route_times`,
`can_stop_at`, ...) instead of computing times yourself.

## Run

```python
from elevsim import run
from algorithms.fifo import Fifo

result = run(Fifo, "scenarios/example.json")
print(result.metrics())
result.save("runs/example__FIFO.json")
```

Command line (from the repository root):

```text
python -m elevsim.run scenarios/example.json algorithms.fifo:Fifo --out runs/
python -m elevsim.grader "runs/*.json" --csv runs/table.csv
python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.02 --pattern uniform --seed 1 -o scenarios/u1.json
```

## Replay

Open `viewer/viewer.html` in a browser and drag a saved result file onto it.

## Tests

```text
python -m pytest
```
