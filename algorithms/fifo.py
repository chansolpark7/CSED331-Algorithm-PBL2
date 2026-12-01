"""Strict FIFO on hall buttons (baseline).

- Hall calls are served in the order their buttons were pressed.
- A free car (idle, nothing planned) takes the oldest unassigned hall call. If
  several cars are free, the one that can get there first takes it (ties: lower id).
- At the hall call the car opens with that call's lamp, so only people going
  that way board. It then drops its riders off in the order they pressed their
  buttons, opening without a lamp so nobody else boards.
- A car never stops on the way for other calls. Only after it has delivered
  everyone does it take the next hall call.
"""

from collections import deque

from elevsim import Algorithm, RoutePlan


class Fifo(Algorithm):
    name = "FIFO"

    def on_init(self, ctx):
        self.queue = deque()                               # (floor, dir), oldest first
        self.plans = [RoutePlan(e.id) for e in ctx.elevators]

    def on_hall_call(self, ctx, floor, dir):
        self.queue.append((floor, dir))

    def on_hall_call_cleared(self, ctx, floor, dir):
        # Normally the call was already taken from the queue when it was assigned.
        if (floor, dir) in self.queue:
            self.queue.remove((floor, dir))

    def on_car_call(self, ctx, elev, floor):
        self.plans[elev.id].add(floor, None)               # drop off only

    def on_tick(self, ctx):
        while self.queue:
            free = [e for e in ctx.elevators if e.is_idle and not self.plans[e.id].stops]
            if not free:
                break
            floor, dir = self.queue.popleft()
            car = min(free, key=lambda e: (e.eta(floor), e.id))
            self.plans[car.id].add(floor, dir)

        for plan in self.plans:
            plan.update(ctx)

        ctx.debug({"queue": [list(c) for c in self.queue],
                   "plans": [plan.to_json() for plan in self.plans]})
