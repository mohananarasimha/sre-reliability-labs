# Lab 07: Dropping Queued Work After the Caller Has Given Up

## QUESTION

[Lab 05](../05-retry-storm-metastability/README.md) kept a backend overloaded after a 10-second slowdown because naive retries refilled a queue of work the callers had already abandoned. The backend served every admitted request anyway.

If a worker, on taking a request, throws it away when the request has already waited longer than the caller's attempt timeout, does the system recover?

## HYPOTHESIS

The attempt timeout is 200 ms and a normal service takes 20 ms, so a request that waited 200 ms in the queue cannot reach its caller in time. Doing that service work keeps a worker busy and holds the queue full. Skipping it should leave workers for requests that are still young enough to succeed, and the success rate after the trigger should be higher than Lab 05's naive runs (~2%, queue stuck at ~500). It does not reduce how many retries the frontend sends. Whether that is enough to get back to the pre-trigger success rate is what this measures.

## SETUP

Same process, image, load, and trigger as Lab 05's `naive` policy. [`run-experiment.sh`](run-experiment.sh) sets `QUEUE_TIMEOUT_MS=200` and runs that stack.

- **Backend:** 4 workers, 20 ms service, queue of 500, nominal 200 req/s. `POST /admin/slow?ms=300&seconds=10` at t=20 s, so service is 320 ms from t=20 s to t=30 s. With `QUEUE_TIMEOUT_MS=200`, a worker that has just taken a request discards it, counts `expired_total`, and returns 503 when that request has already waited at least 200 ms. It does not sleep. `0` is Lab 05's behavior: every admitted request is served.
- **Frontend:** `RETRY_POLICY=naive`. 200 ms timeout per attempt, up to 3 retries, immediate. A 503 from a discarded request is retried, same as any other 503.
- **Client:** open loop, 120 req/s, 90 s.

The runner refuses to start unless the backend reports `queue_timeout_ms` of 200.

```bash
cd labs/07-queue-timeout
make run RUN=1
make run RUN=2
```

## VARIABLE

`QUEUE_TIMEOUT_MS`: unset (Lab 05 naive runs, served every admitted request) versus `200`. Retry policy, load, trigger, capacity, and queue length are the same.

## METRIC

Same as Lab 05. Client success before the trigger, after it (t=30–90 s), and in the last 30 s. Recovery is the first of 5 consecutive seconds at or above 99% success after the trigger ended. Also the backend queue depth, attempts per frontend request, and how many attempts were expired.

## RESULT

Two runs. The trigger fired at t=20.08 s in both. Summaries: [`results/`](results/).

| Run | Baseline | Success t=30–90 s | Success t=60–90 s | Recovered | Attempts per request (t=30–90 s) | Expired (t=30–90 s) | Queue at end |
|---|---|---|---|---|---|---|---|
| 1 | 100% (2400/2400) | 18.96% (1365/7200) | 18.89% (680/3600) | not within 60 s | 3.72 | 15,828 of 26,747 | 79 |
| 2 | 100% (2400/2400) | 19.18% (1381/7200) | 18.69% (673/3600) | not within 60 s | 3.72 | 16,119 of 26,777 | 59 |

`late_sends` was 0 in both. The queue-full 503 count was 0 in run 1 and 13 in run 2.

During the slowdown (t=20–30 s) success was 1.83% and 2.42%. The sampled queue reached 500 in both runs.

After t=30 s the queue did not stay at 500. Every 5-second sample from t=30 s to t=89 s was between 83 and 96. Every 5-second success bucket in that same window was between 16.7% and 21.5%. There was no climb toward 99%.

Lab 05's naive runs, with this timeout left at 0, were 2.17% and 2.18% success for t=30–90 s, attempts per request 3.95, and the queue stayed at 493–500 through t=89 s. Those runs were not repeated today. The client, trigger, and capacity are the ones Lab 05 recorded.

## INTERPRETATION

- The healthy path is unchanged. Before the trigger the queue was empty, nothing waited 200 ms, and success was 100%.
- While service itself is 320 ms, the timeout cannot help. A request that waits 0 ms still misses a 200 ms attempt budget. Both runs failed the slowdown about as hard as Lab 05.
- After the trigger, discarding stale queue entries did change the failure. The queue fell from 500 to around 90 and stayed there, and about 59% of backend attempts in that window were expired rather than served. Success rose from about 2% to about 19%.
- It did not end the overload. The frontend was still making 3.72 attempts per request, and the success rate was flat through the last 30 s. A queue near 90 at roughly the backend's service rate is still several hundred milliseconds of wait, so new requests keep aging past 200 ms, getting discarded, and being retried. The timeout stops workers from spending 20 ms on the oldest entries. The retries put those entries back.

## LESSON

Throwing away work whose caller is already gone is not the same as doing less work. It raises how much of the backend's effort lands on a caller who is still waiting, from about 2% to about 19% here, and it stops the queue from sitting at its cap. The retry policy still decides how many attempts arrive. Lab 05's retry budget, which cut attempts per request to about 1.0, was what brought this same stack back to 100%. A queue timeout did not.

## LIMITATIONS

- The no-timeout numbers are Lab 05's, from earlier runs of the same stack. This lab did not repeat them.
- Two runs, one timeout (200 ms, equal to the attempt timeout), one load, one trigger. No other timeout was tried.
- A request is discarded only after a worker takes it, and only based on queue wait. A request that waited 100 ms and then hits the 320 ms slow service is still served.
- The frontend treats the discard 503 as a failed attempt and retries it immediately. Coupling the timeout to "do not retry this" was not tested. [Lab 08](../08-admission/README.md) is the other end of the same idea: refuse the request before it waits. With naive retries still on, that held the queue at about 40 and left success after the trigger at about 3%.
- Service time is `time.sleep`, as in Lab 05. One frontend process.
