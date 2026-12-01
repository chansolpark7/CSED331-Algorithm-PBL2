"""Random scenario generator.

    python -m elevsim.generate --floors 100 --elevators 2 --duration 3600 --rate 0.05 \
        --pattern uniform --seed 1 -o scenarios/u1.json

Patterns:
    uniform    origin and destination uniformly random
    up_peak    80% of trips start at the lobby (morning)
    down_peak  80% of trips end at the lobby (evening)
    lunch      40% to the lobby, 40% from the lobby, 20% between other floors
"""

from __future__ import annotations

import argparse
import random
import sys

from .physics import TimeModel
from .scenario import Scenario

PATTERNS = ("uniform", "up_peak", "down_peak", "lunch")


def generate(num_floors: int, num_elevators: int, duration: int, rate: float, pattern: str = "uniform",
             seed: int = 0, lobby: int = 1, max_group: int = 1, T_floor: int = 1, T_stop: int = 2,
             name: str = None) -> Scenario:
    """Poisson arrivals with ``rate`` requests per tick over ``[0, duration)``."""
    if pattern not in PATTERNS:
        raise ValueError(f"pattern must be one of {PATTERNS}")
    rng = random.Random(seed)

    def other_than(f: int) -> int:
        x = rng.randint(1, num_floors - 1)
        return x + 1 if x >= f else x

    def trip():
        r = rng.random()
        if pattern == "up_peak" and r < 0.8:
            return lobby, other_than(lobby)
        if pattern == "down_peak" and r < 0.8:
            return other_than(lobby), lobby
        if pattern == "lunch":
            if r < 0.4:
                return other_than(lobby), lobby
            if r < 0.8:
                return lobby, other_than(lobby)
        s = rng.randint(1, num_floors)
        return s, other_than(s)

    requests = []
    t = rng.expovariate(rate) if rate > 0 else duration
    while t < duration:
        s, d = trip()
        requests.append((int(t), s, d, rng.randint(1, max_group)))
        t += rng.expovariate(rate)

    return Scenario(
        name=name or f"{pattern}-f{num_floors}-e{num_elevators}-s{seed}",
        num_floors=num_floors,
        num_elevators=num_elevators,
        requests=requests,
        start_floors=[lobby] * num_elevators,
        time_model=TimeModel(T_floor, T_stop),
        seed=seed,
    )


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m elevsim.generate", description="Generate a random scenario.")
    ap.add_argument("--floors", type=int, default=100)
    ap.add_argument("--elevators", type=int, default=2)
    ap.add_argument("--duration", type=int, default=3600, help="ticks during which requests arrive")
    ap.add_argument("--rate", type=float, default=0.02, help="requests per tick")
    ap.add_argument("--pattern", choices=PATTERNS, default="uniform")
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--lobby", type=int, default=1)
    ap.add_argument("--max-group", type=int, default=1, help="n_i is uniform in [1, max-group]")
    ap.add_argument("--t-floor", type=int, default=1)
    ap.add_argument("--t-stop", type=int, default=2)
    ap.add_argument("--name")
    ap.add_argument("-o", "--out", required=True)
    args = ap.parse_args(argv)

    sc = generate(args.floors, args.elevators, args.duration, args.rate, args.pattern, args.seed,
                  args.lobby, args.max_group, args.t_floor, args.t_stop, args.name)
    sc.save(args.out)
    print(f"{args.out}: {len(sc.requests)} requests, {sum(r.n for r in sc.requests)} passengers")
    return 0


if __name__ == "__main__":
    sys.exit(main())
