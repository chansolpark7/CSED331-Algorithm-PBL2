# FIFO (First-In, First-Out) Elevator Scheduling

*Algorithm PBL2 Team 1. Research notes for the FIFO baseline (owner: Chansol)*

## 1. Summary

FIFO (also called **FCFS**, First-Come, First-Served) serves requests strictly in the order they were made. It is the simplest
possible scheduler and the standard **baseline** when comparing elevator or disk scheduling algorithms.

The core rule fits in one line, but applying it to **two elevators** with **travel and stop times** leaves several design
choices open. These choices change the results, so the team should agree on them before comparing FIFO with SCAN,
LOOK and our own algorithm.

## 2. Background

FIFO comes from **disk scheduling** in operating systems, where a disk head moves across cylinders to serve read/write
requests. The textbook set is FCFS, SSTF, SCAN, C-SCAN, LOOK and C-LOOK (see Silberschatz et al., *Operating System
Concepts*, "Disk Scheduling"). The analogy to elevators is direct:

| Disk scheduling | Elevator scheduling |
|---|---|
| Disk head | Elevator car |
| Cylinder number | Floor |
| I/O request for cylinder *c* | Call at floor *s* (and later destination *d*) |
| Seek distance | Travel distance (floors) |
| One head | Two cars in our setting |

The elevator problem differs in three ways:

1. Each request has **two points** (pick-up `s` and drop-off `d`) instead of one.
2. There can be **several cars**, so the scheduler also decides *which* car serves a request.
3. Each stop costs time (doors, boarding), so the number of stops matters as well as the distance.

## 3. Problem setting (from the team Notion)

- Input: an array of requests `R_i = (t_i, s_i, d_i, n_i)`
  - `t_i`: time the call is made
  - `s_i`: departure floor
  - `d_i`: destination floor
  - `n_i`: number of people (**not used by FIFO**, SCAN or LOOK)
- 2 elevators, 100 floors, separate up/down buttons on each floor.
- Requests larger than the car capacity are removed from the input in advance.
- Output: the sequence of stops made by each elevator.

## 4. Definition

**Order key.** Requests are served in increasing `t_i`. Ties (same `t_i`) are broken by input index `i`.

**Strict FIFO (proposed baseline).**

1. Every request that has arrived (`t_i <= now`) and is not yet assigned waits in one **global queue**, in arrival order.
2. When at least one elevator is **idle**, the request at the head of the queue is assigned to an idle elevator.
3. The assigned elevator travels to `s_i` and stops (pick-up). It then travels to `d_i` and stops (drop-off).
4. While serving a request, the elevator **does not stop for anyone else**, even if it passes a waiting passenger going the
   same way.
5. After the drop-off the elevator becomes idle **at `d_i`** and stays there. It does not park anywhere else.

Online constraint: the scheduler may only use requests with `t_i <= now`. The whole input array is given at once, but
reading future requests would turn FIFO into an offline algorithm and make the comparison unfair.

## 5. Design choices

"Serve the first request first" leaves the following open. The **bold** option is the one proposed for our baseline.

| Question | Options | Notes |
|---|---|---|
| Which elevator gets the head request when both are idle? | **Nearest to `s_i`** (tie: lower elevator id) / always elevator 0 / round-robin | Nearest is the natural choice and costs nothing |
| What if no elevator is idle? | **Wait in the queue until one becomes idle** / pre-assign to the elevator that will be free first | Pre-assigning is already a dispatching strategy, not plain FIFO |
| Pick up other passengers on the way? | **No** / yes, if same direction and capacity allows | "Yes" turns FIFO into a collective-control algorithm close to SCAN/LOOK |
| Batch requests waiting at the same floor? | **No** / take all queued requests at `s_i` going the same way | Batching is a common "improved FIFO", useful as an optional variant |
| Idle behavior | **Stay at the last floor** / return to lobby | Parking strategies belong to our own algorithm (predictive parking) |
| Is `d_i` known at call time? | **Does not matter for strict FIFO** | The car serves one request at a time, so learning `d_i` at boarding gives the same schedule |

Because of the last row, strict FIFO works the same with conventional up/down buttons and with destination-dispatch
panels. That keeps it a clean baseline.

### Capacity

Strict FIFO carries one request at a time, and requests larger than capacity are removed from the input, so capacity is
never exceeded. Capacity only matters for the batching or en-route variants.

## 6. Time model (needs team agreement)

FIFO's output and every metric depend on a shared time model. A simple model that fits the team's level of detail:

- `T_floor`: time to move one floor (e.g. 1 time unit)
- `T_stop`: time spent at each stop for doors and boarding (e.g. 2 time units)
- No acceleration and no difference between up and down.

All four implementations (FIFO, SCAN, LOOK, ours) must use the **same** parameters, or the comparison is meaningless.

## 7. Pseudocode

```text
input:  requests R[0..n-1], each (t, s, d), sorted by (t, index)
params: num_elevators, T_floor, T_stop, start_floor
output: for each elevator, a list of stops (arrival_time, floor, event)

for each elevator e:
    e.floor   <- start_floor
    e.free_at <- 0                          # time at which e becomes idle
    e.stops   <- []

queue <- empty FIFO queue
next  <- 0                                  # index of the next request not yet arrived

while next < n or queue is not empty:
    # time of the next decision: an elevator becomes free or a request arrives
    now <- min over e of e.free_at
    if queue is empty:
        now <- max(now, R[next].t)

    # move every request that has arrived by now into the queue
    while next < n and R[next].t <= now:
        queue.push(R[next]); next <- next + 1

    # assign the head of the queue to idle elevators, in order
    while queue is not empty and some elevator has free_at <= now:
        r <- queue.pop_front()
        e <- argmin over idle elevators of (|e.floor - r.s|, e.id)

        t_pick <- now + |e.floor - r.s| * T_floor
        e.stops.append((t_pick, r.s, pickup r))
        t_drop <- t_pick + T_stop + |r.s - r.d| * T_floor
        e.stops.append((t_drop, r.d, dropoff r))

        e.floor   <- r.d
        e.free_at <- t_drop + T_stop
```

Notes:

- An idle elevator starts moving at `now`, the time it is assigned. Elevators never move while idle.
- If the car is already at `s_i` (distance 0) it still makes the pick-up stop and pays `T_stop`.
- Wait time of request *i* = `t_pick - t_i`. Journey time = `t_drop - t_i`.

### Complexity

- Sorting the input: `O(n log n)`. Queue operations: `O(1)` each.
- Choosing an elevator: `O(m)` for `m` elevators.
- Total: `O(n log n + n·m)`. FIFO's computation cost is negligible. Its weakness is schedule quality, not speed.

## 8. Worked example

Setup: 2 elevators (A, B), both at floor 1 at time 0, `T_floor = 1`, `T_stop = 2`.

| Request | t | s | d | Direction |
|---|---|---|---|---|
| R1 | 0 | 5 | 1 | down |
| R2 | 1 | 3 | 8 | up |
| R3 | 2 | 5 | 9 | up |
| R4 | 3 | 6 | 2 | down |

Timeline:

| Time | Event |
|---|---|
| 0 | R1 arrives. A and B are both idle at floor 1, equally far from floor 5, so the tie goes to **A**. |
| 1 | R2 arrives. B is idle, so **B** takes it. |
| 2, 3 | R3 and R4 arrive. No elevator is idle, so they wait in the queue. |
| 3 | B picks up R2 at floor 3 and leaves at 5. |
| 4 | A picks up R1 at floor 5 and leaves at 6. |
| 7 | B **passes floor 5**, where R3 has been waiting since t = 2 to go up. Strict FIFO does not stop. |
| 10 | A drops off R1 at floor 1. B drops off R2 at floor 8. Both are idle at 12. |
| 12 | Head of queue: R3 (s = 5). A is 4 floors away and B is 3, so **B** takes R3. **A** takes R4. |
| 15 | B picks up R3 at floor 5. |
| 17 | A picks up R4 at floor 6. |
| 21 | B drops off R3 at floor 9. |
| 23 | A drops off R4 at floor 2. |

Output:

```text
A: (4, 5F), (10, 1F), (17, 6F), (23, 2F)
B: (3, 3F), (10, 8F), (15, 5F), (21, 9F)
```

Metrics:

| Request | Wait (`t_pick - t`) | Journey (`t_drop - t`) |
|---|---|---|
| R1 | 4 | 10 |
| R2 | 2 | 9 |
| R3 | 13 | 19 |
| R4 | 14 | 20 |

If B had been allowed to stop for R3 at t = 7, R3's wait would have dropped from 13 to 5, and B could have carried R2
and R3 in one trip. This is the inefficiency that SCAN and LOOK fix.

## 9. Properties

**Strengths**

- **No starvation.** Every request is eventually served, and the waiting order is predictable.
- **Fair in order:** no request is overtaken by a later one. It is not fair in waiting time: a short trip can wait behind
  a long one.
- **Simple and easy to verify,** which makes it a reliable baseline and a good test of the shared simulator.
- **Works well at very low load.** When requests rarely overlap, every call is served at once by the nearest idle car, which
  is about as good as any algorithm can do.

**Weaknesses**

- **No batching:** one request per trip, so throughput is low.
- **Ignores passengers on the way,** as in the worked example.
- **Zigzag motion:** long empty trips between unrelated requests waste time and energy.
- **Unstable under heavy load:** when requests arrive faster than elevators can serve them, the queue grows without bound
  and wait times keep increasing.

### Rough capacity estimate

For uniformly random floors on `N` floors, the average distance between two random floors is about `N/3`. Serving one
request takes an empty trip to `s` (about `N/3`), a loaded trip to `d` (about `N/3`) and two stops:

```text
service time ≈ (2N/3)·T_floor + 2·T_stop
```

With `N = 100`, `T_floor = 1`, `T_stop = 2`, this is about **71 time units per request per elevator**. Two elevators handle
about **1 request every 35 time units**. Above that arrival rate, FIFO's queue keeps growing. This number is useful for
choosing the request rates in each test scenario (for example, the exam-period scenario should exceed it).

## 10. Expected behavior in our scenarios

| Scenario | Expected FIFO behavior |
|---|---|
| Exam period (heavy, irregular) | Worst case. The queue grows and wait times rise sharply. Shows the gap to SCAN, LOOK and ours most clearly. |
| Non-exam period (light, routine) | Wait times close to the other algorithms. Uses more energy, because it never shares trips. |
| Event days (bursts, e.g. many people from the lobby going up) | Poor. A crowd at one floor is served one request per trip, even when all of them go the same way. |

## 11. Role in the project

- **Lower-bound baseline** for SCAN, LOOK and our algorithm.
- **First test of the shared simulator and evaluator,** because its expected output can be checked by hand (as in
  Section 8).
- Optional variant: **FIFO with same-floor batching,** to show how much is gained just by sharing trips.

## 12. Open questions for the team

1. **Time model:** values of `T_floor` and `T_stop`, shared by all algorithms.
2. **Output format:** one stop list per elevator, with timestamps, e.g. `[(time, floor), …]`. The current example
   `(1F, 3F, 2F, 4F, …)` has one list and no times, which is not enough to compute wait times with two elevators.
3. **Initial positions** of the two elevators (e.g. both at floor 1).
4. **Online rule:** confirm that every algorithm may only use requests with `t_i <= now`.
5. **Tie-break rules** (both elevators idle and equally far): lower elevator id.
6. Who builds the **shared evaluator** that computes metrics from each algorithm's output.

## References

- A. Silberschatz, P. B. Galvin, G. Gagne, *Operating System Concepts*, "Mass-Storage Structure: Disk Scheduling"
  (FCFS, SSTF, SCAN, C-SCAN, LOOK).
- G. Barney, *Elevator Traffic Handbook: Theory and Practice* (traffic patterns, handling capacity, collective control).
- Team Notion references: "Elevator Scheduling Algorithms: FCFS, SSTF, SCAN and LOOK" and "The Elevator Problem".
