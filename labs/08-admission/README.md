# Lab 08: Refusing Requests Whose Queue Wait Would Miss the Deadline

## QUESTION

[Lab 07](../07-queue-timeout/README.md) let every request into a queue of 500 and discarded it only after it had already waited too long. With a 150 ms limit that ended the retry storm. With a 200 ms limit, equal to the caller's attempt timeout, it did not.

If the backend instead refuses a request at the door, when the queue is already long enough that the wait would be too long, does the system recover? Does the threshold matter the same way?

## HYPOTHESIS

A request admitted with an estimated wait of `W` answers at about `W` plus 20 ms of service, plus whatever the four in-service requests still have left (up to 20 ms). The attempt timeout is 200 ms.

- At `W = 200 ms`, an admitted request answers after its caller has given up. The queue should sit at the threshold instead of the cap, but the retries should stay high and the storm should continue.
- At `W = 150 ms`, an admitted request answers in about 190 ms or less, so the first attempt should succeed, retries should fall toward 1 attempt per request, and the system should recover once the slowdown ends.

## SETUP

Same process, image, load, and trigger as Lab 05's `naive` policy. [`run-experiment.sh`](run-experiment.sh) sets `ADMIT_MAX_WAIT_MS` and `QUEUE_TIMEOUT_MS=0`.

- **Backend:** 4 workers, 20 ms service, queue of 500. The estimate for a new arrival is `waiting × current service time / 4`. Current service time includes the +300 ms slowdown while it is active. When that estimate is at least `ADMIT_MAX_WAIT_MS`, the backend returns 503 immediately and counts `shed_total`. It does not enqueue the request.
  - At 200 ms: refused at 40 waiting at 20 ms service (`40 × 20 / 4 = 200`), at 3 waiting at 320 ms (`3 × 320 / 4 = 240`).
  - At 150 ms: refused at 30 waiting at 20 ms service (`30 × 20 / 4 = 150`), at 2 waiting at 320 ms (`2 × 320 / 4 = 160`).
- **Frontend:** `RETRY_POLICY=naive`. A shed 503 is retried, same as any other 503.
- **Client:** open loop, 120 req/s, 90 s. The slowdown is +300 ms for 10 s at t=20 s.

The runner refuses to start unless the backend reports the requested `admit_max_wait_ms` and a `queue_timeout_ms` of 0. Raw files go to `../05-retry-storm-metastability/tmp/lab08-admission-<N>ms-run<R>-*`.

The same-day control (no timeout, no admission) is Lab 07's [`control-run1`](../07-queue-timeout/results/control-run1-summary.json) and [`control-run2`](../07-queue-timeout/results/control-run2-summary.json), run on Dec 8 between these runs.

```bash
cd labs/08-admission
make run RUN=1 MS=150
make run RUN=1 MS=200
```

## VARIABLE

`ADMIT_MAX_WAIT_MS`: `0` (control), `200`, `150`. Retry policy, load, trigger, capacity, and the queue cap are the same. The Lab 07 queue timeout is off.

## METRIC

Same as Lab 05. Client success before the trigger, during it, after it (t=30–90 s), and in the last 30 s. Recovery is the first of 5 consecutive seconds at or above 99% success after the trigger ended. Also the queue depth and how many attempts were shed.

## RESULT

Six runs. The trigger fired between t=20.04 s and t=20.10 s in every run. The 200 ms runs were on Dec 3. The control and the 150 ms runs were on Dec 8. Summaries: [`results/`](results/).

| Setting | Run | Baseline | During slowdown | Success t=30–90 s | Success t=60–90 s | Recovered | Attempts per request (t=30–90 s) | Shed (t=30–90 s) | Queue t=30–89 s |
|---|---|---|---|---|---|---|---|---|---|
| control (0) | 1 | 100% | 0.50% (6/1200) | 3.06% (220/7200) | 2.64% (95/3600) | not within 60 s | 3.94 | 0 of 28,253 | 497–500 |
| control (0) | 2 | 100% | 0.83% (10/1200) | 2.60% (187/7200) | 3.25% (117/3600) | not within 60 s | 3.95 | 0 of 28,571 | 497–500 |
| 200 ms | 1 | 100% | 1.17% (14/1200) | 3.21% (231/7200) | 3.39% (122/3600) | not within 60 s | 3.94 | 16,931 of 28,393 | 37–40 |
| 200 ms | 2 | 100% | 0.75% (9/1200) | 2.78% (200/7200) | 3.33% (120/3600) | not within 60 s | 3.95 | 16,856 of 28,261 | 37–40 |
| 150 ms | 1 | 100% | 0.75% (9/1200) | 99.56% (7168/7200) | 100% (3600/3600) | t=31 s (1 s after) | 1.04 | 341 of 7,465 | 0 |
| 150 ms | 2 | 100% | 1.08% (13/1200) | 99.39% (7156/7200) | 100% (3600/3600) | t=31 s (1 s after) | 1.04 | 350 of 7,440 | 0 |

Baseline was 2400/2400 in every run. The queue column is the 5-second samples. Queue-full rejections and expired requests were 0 in every admission run. `late_sends` was 18 in control run 1 and 0 in every other run.

In the 150 ms runs the runner's 1-second queue samples (not committed) were at most 2 during the slowdown. The largest sample in each run, 18 and 19, came at t=30.6 s and t=30.7 s, right after service time dropped back to 20 ms. `shed_total` stopped increasing at those same samples. The 5-second success bucket t=30–34 s was 94.67% and 92.67%, and every bucket from t=35 s on was 100%. In the last 30 s attempts per request were 1.00 and nothing was shed.

In the 200 ms runs the sampled maximum was 40, the admit threshold, not the queue cap of 500. The last 5-second bucket, t=85–89 s, was 8.2% and 8.3%, with the queue still at 38 and 40.

## INTERPRETATION

- Before the trigger the queue was empty, nothing was shed, and success was 100% at every setting.
- During the slowdown the admit line drops to 2 or 3 waiting and success stays near zero. An admitted request still takes 320 ms, which is already past the 200 ms attempt timeout.
- **At 200 ms the gate holds the queue exactly at the deadline.** The queue sat at 37–40 while the backend admitted about 191 attempts/s. By Little's law that is a mean wait of 206–207 ms, before the 20 ms of service. The backend served about 190 requests/s, and about 3.3–3.9/s became client successes. Retries stayed at 3.94–3.95 per request, and success was the same as the control (about 3%).
- **At 150 ms the gate ends the storm 1 s after the slowdown ends.** An admitted request waits at most about 150 ms, answers before 200 ms, and the first attempt succeeds. Attempts per request drop to about 1.0 and the offered load is back to 120 req/s.
- Compared with Lab 07 at 150 ms, admission held the queue at 2 during the slowdown instead of letting it reach 422–457, and refused about 340 attempts after the trigger instead of expiring 440–490. Success after the trigger was slightly lower (99.4–99.6% versus 100%), because the t=30–34 s bucket was 93–95% instead of 100%. Two runs per setting are not enough to say whether that gap is real.

## LESSON

Refusing work at the door ends this retry storm only if the admit threshold is shorter than the caller's deadline minus the work that still has to happen. A threshold equal to the deadline keeps a queue of requests that are already as old as the caller's timeout. On this stack that was no better than doing nothing (about 3%). With 50 ms of room it recovered 1 s after the slowdown, with naive retries still on.

## LIMITATIONS

- Two runs per setting, one load, one trigger. Only 150 ms and 200 ms were tried.
- The 200 ms runs are from Dec 3. The control and 150 ms runs are from Dec 8.
- The estimate does not include the service time of the request being admitted, or how long the four in-service requests have left. The 150 ms setting leaves room for both by hand. Nothing in the backend computes that margin.
- A shed 503 is retried immediately. Not retrying a shed attempt was not tested. LIFO queueing was not tested.
- Service time is `time.sleep`, as in Lab 05. One frontend process.
