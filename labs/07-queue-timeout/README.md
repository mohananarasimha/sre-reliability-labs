# Lab 07: Dropping Queued Work After the Caller Has Given Up

## QUESTION

[Lab 05](../05-retry-storm-metastability/README.md) kept a backend overloaded after a 10-second slowdown because naive retries refilled a queue of work the callers had already abandoned. The backend served every admitted request anyway.

If a worker, on taking a request, throws it away when the request has already waited too long to reach its caller in time, does the system recover? And how long is "too long"?

## HYPOTHESIS

The frontend's attempt timeout is 200 ms and a normal service takes 20 ms. A request that is still served must finish its wait **and** its service inside 200 ms. A queue timeout of 200 ms therefore discards only requests that are already lost and still serves requests that will finish after the deadline. A timeout of 150 ms leaves 50 ms for the 20 ms service, so a request that is served should reach its caller in time.

- At 200 ms the queue should stop sitting at its cap of 500, but most served work should still be late, so retries stay high and the storm continues.
- At 150 ms served work should be on time, first attempts should succeed again, retries should fall toward 1 attempt per request, and the queue should drain once the slowdown ends.

## SETUP

Same process, image, load, and trigger as Lab 05's `naive` policy. [`run-experiment.sh`](run-experiment.sh) sets `QUEUE_TIMEOUT_MS`, keeps Lab 08's admission check off (`ADMIT_MAX_WAIT_MS=0`), and runs that stack.

- **Backend:** 4 workers, 20 ms service, queue of 500, nominal 200 req/s. `POST /admin/slow?ms=300&seconds=10` at t=20 s, so service is 320 ms from t=20 s to t=30 s. With `QUEUE_TIMEOUT_MS` above 0, a worker that has just taken a request discards it, counts `expired_total`, and returns 503 when that request has already waited at least that long. It does not sleep. `0` is Lab 05's behavior: every admitted request is served.
- **Frontend:** `RETRY_POLICY=naive`. 200 ms timeout per attempt, up to 3 retries, immediate. A 503 from a discarded request is retried, same as any other 503.
- **Client:** open loop, 120 req/s, 90 s.
- **Why 150 ms:** a served request finishes at its wait plus 20 ms of service. With a 150 ms limit that is at most 170 ms, which still leaves 30 ms of margin under the 200 ms attempt timeout.

The runner refuses to start unless the backend reports the requested `queue_timeout_ms` and an `admit_max_wait_ms` of 0. Raw files go to `../05-retry-storm-metastability/tmp/lab07-<setting>-run<N>-*`, so they do not overwrite Lab 05 or Lab 08.

```bash
cd labs/07-queue-timeout
make control RUN=1      # QUEUE_TIMEOUT_MS=0, same-day control
make run RUN=1 MS=150
make run RUN=1 MS=200
```

## VARIABLE

`QUEUE_TIMEOUT_MS`: `0` (control), `200`, `150`. Retry policy, load, trigger, capacity, and queue length are the same.

## METRIC

Same as Lab 05. Client success before the trigger, during it (t=20–30 s), after it (t=30–90 s), and in the last 30 s. Recovery is the first of 5 consecutive seconds at or above 99% success after the trigger ended. Also the backend queue depth, attempts per frontend request, and how many attempts were expired.

## RESULT

Six runs. The control and 150 ms runs were on Dec 8, interleaved (control, 150 ms, Lab 08, then repeated). The 200 ms runs were on Dec 3, before Lab 08's admission code existed in the backend; it is off in every run here. The trigger fired between t=20.04 s and t=20.11 s in every run. Summaries: [`results/`](results/).

| Setting | Run | Baseline | During slowdown | Success t=30–90 s | Success t=60–90 s | Recovered | Attempts per request (t=30–90 s) | Expired (t=30–90 s) | Queue t=30–89 s |
|---|---|---|---|---|---|---|---|---|---|
| control (0) | 1 | 100% | 0.50% (6/1200) | 3.06% (220/7200) | 2.64% (95/3600) | not within 60 s | 3.94 | 0 of 28,253 | 497–500 |
| control (0) | 2 | 100% | 0.83% (10/1200) | 2.60% (187/7200) | 3.25% (117/3600) | not within 60 s | 3.95 | 0 of 28,571 | 497–500 |
| 200 ms | 1 | 100% | 1.83% (22/1200) | 18.96% (1365/7200) | 18.89% (680/3600) | not within 60 s | 3.72 | 15,828 of 26,747 | 86–96 |
| 200 ms | 2 | 100% | 2.42% (29/1200) | 19.18% (1381/7200) | 18.69% (673/3600) | not within 60 s | 3.72 | 16,119 of 26,777 | 83–94 |
| 150 ms | 1 | 100% | 5.00% (60/1200) | 100% (7200/7200) | 100% (3600/3600) | t=30 s (0 s after) | 1.04 | 438 of 7,465 | 0 |
| 150 ms | 2 | 100% | 4.58% (55/1200) | 100% (7200/7200) | 100% (3600/3600) | t=30 s (0 s after) | 1.03 | 493 of 7,379 | 0 |

Baseline was 2400/2400 in every run. The queue column is the 5-second samples. In the control, queue-full rejections after the trigger were 16,950 and 17,040. In the 200 ms runs they were 0 and 13. `late_sends` was 18 in control run 1 and 0 in every other run.

In the 150 ms runs the queue reached 457 and 422 during the slowdown. It was 0 at the first 5-second sample after t=30 s. The backend's `expired_total` stopped increasing at t=31.8 s and t=30.9 s (the runner's 1-second stats, which are not committed). In the last 30 s both runs had 1.00 attempts per request and 0 expired.

The control reproduces Lab 05's naive runs on today's code (Lab 05 recorded 2.17% and 2.18%, queue 493–500).

## INTERPRETATION

- The healthy path is unchanged at either setting. Before the trigger the queue was empty and success was 100%.
- While service itself is 320 ms, no queue timeout can save a 200 ms attempt. Every setting failed the slowdown.
- **200 ms discards only work that is already lost and serves work that will be late.** The sampled queue sat at 83–96 while the backend admitted about 446 attempts/s. By Little's law, that is a mean wait of 90 / 446 ≈ 0.20 s (201 and 203 ms per run). A request that reaches a worker after about 200 ms of waiting and then needs 20 ms of service answers after the caller's timeout. The backend served about 180 requests/s, but only about 23/s became a client success (12.5% and 13.0% of served work). The rest timed out, were retried, and kept attempts at 3.72 per request, more than twice the backend's capacity.
- **150 ms ends the storm as soon as the slowdown ends.** A request that is served had waited at most 150 ms, so it answers within about 170 ms and the first attempt succeeds. Attempts per request fall to about 1.0, the offered load falls back to 120 req/s against a capacity of about 200 req/s, and the backlog left over from the slowdown is expired within about 2 s.
- The difference between the two settings is the 20 ms of service plus a margin, not the idea of a queue timeout. At 200 ms the timeout turns a full queue into a queue that sits just at the deadline, so almost no served request finishes in time.

## LESSON

A queue timeout breaks this retry storm only if it is shorter than the caller's deadline minus the time the work still needs. Here that is 200 ms − 20 ms, and 150 ms recovered at once with naive retries still on. Setting the timeout equal to the caller's deadline looks safe but still serves mostly late responses: success after the trigger was about 19%, compared with about 3% for the control.

## LIMITATIONS

- Two runs per setting, one load (120 req/s), one trigger (+300 ms for 10 s). Only 150 ms and 200 ms were tried. The setting at which recovery stops was not searched for.
- The 200 ms runs are from Dec 3. The control and the 150 ms runs are from Dec 8, on a backend that also contains Lab 08's admission code, which was off.
- A request is discarded only after a worker takes it, and only based on queue wait. A request that waited 100 ms and then hits the 320 ms slow service is still served.
- The frontend retries a discard 503 immediately. Not retrying it was not tested.
- Service time is `time.sleep`, as in Lab 05. One frontend process. Whether a real service has a stable 20 ms to subtract from its deadline was not measured.
- [Lab 08](../08-admission/README.md) measures refusing the request before it waits, with the same two thresholds.
