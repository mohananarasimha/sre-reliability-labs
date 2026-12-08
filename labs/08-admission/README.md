# Lab 08: Refusing Requests Whose Queue Wait Would Miss the Deadline

## QUESTION

[Lab 07](../07-queue-timeout/README.md) let every request into a queue of 500, then discarded it only after it had already waited 200 ms. Success after the trigger rose from about 2% to about 19%, and the storm did not end.

If the backend instead refuses a request at the door, when the queue is already long enough that the wait would miss the caller's 200 ms attempt timeout, does the system recover?

## HYPOTHESIS

A request that would wait 200 ms before service cannot meet a 200 ms attempt timeout, and service itself still takes 20 ms. Refusing those requests should keep the queue far below 500 and should cost less than serving them. It does not change how many retries the frontend sends. Lab 07 already showed that failing the stale attempts, without cutting retries, was not enough to recover. This run measures the same question for a refusal at admission time rather than after the wait.

## SETUP

Same process, image, load, and trigger as Lab 05's `naive` policy. [`run-experiment.sh`](run-experiment.sh) sets `ADMIT_MAX_WAIT_MS=200` and `QUEUE_TIMEOUT_MS=0`.

- **Backend:** 4 workers, 20 ms service, queue of 500. The estimate for a new arrival is `waiting × current service time / 4`. Current service time includes the +300 ms slowdown while it is active. When that estimate is at least 200 ms, the backend returns 503 immediately and counts `shed_total`. It does not enqueue the request. At 20 ms service the threshold is 40 waiting (`40 × 20 / 4 = 200`). At 320 ms service it is 3 waiting (`3 × 320 / 4 = 240`).
- **Frontend:** `RETRY_POLICY=naive`. A shed 503 is retried, same as any other 503.
- **Client:** open loop, 120 req/s, 90 s. The slowdown is +300 ms for 10 s at t=20 s.

The runner refuses to start unless the backend reports `admit_max_wait_ms` of 200 and `queue_timeout_ms` of 0.

```bash
cd labs/08-admission
make run RUN=1
make run RUN=2
```

## VARIABLE

Admission. Lab 05 and Lab 07 admit until the queue holds 500. This lab also refuses a request whose estimated queue wait is already at least 200 ms. Retry policy, load, trigger, capacity, and the queue cap are the same. The Lab 07 queue timeout is off.

## METRIC

Same as Lab 05. Client success before the trigger, after it (t=30–90 s), and in the last 30 s. Recovery is the first of 5 consecutive seconds at or above 99% success after the trigger ended. Also the queue depth and how many attempts were shed.

## RESULT

Two runs. The trigger fired at t=20.10 s and t=20.06 s. Summaries: [`results/`](results/).

| Run | Baseline | During the slowdown | Success t=30–90 s | Success t=60–90 s | Recovered | Attempts per request (t=30–90 s) | Shed (t=30–90 s) |
|---|---|---|---|---|---|---|---|
| 1 | 100% (2400/2400) | 1.17% (14/1200) | 3.21% (231/7200) | 3.39% (122/3600) | not within 60 s | 3.94 | 16,931 of 28,393 |
| 2 | 100% (2400/2400) | 0.75% (9/1200) | 2.78% (200/7200) | 3.33% (120/3600) | not within 60 s | 3.95 | 16,856 of 28,261 |

`late_sends` was 0. Queue-full rejections were 0. Expired requests were 0, because the queue timeout was off.

During the slowdown the sampled queue was 3. From t=30 s through t=89 s every 5-second sample was between 37 and 40. The sample taken after the client had stopped was 0 in both runs. The sampled maximum was 40, which is the admit threshold, not the queue cap of 500.

From t=30 s through t=84 s every 5-second success bucket was between 1.5% and 3.8%. The last bucket, t=85–89 s, was 8.2% and 8.3%, with the queue still at 38 and 40. That is one bucket, not five seconds at or above 99%.

For comparison, on this same stack with naive retries: Lab 05 (no timeout, no admission) was about 2.2% success after the trigger with the queue stuck near 500. Lab 07 (discard after a 200 ms wait, no admission) was 19.0% and 19.2%, with the queue around 90. Those runs were not repeated for this lab.

## INTERPRETATION

- Before the trigger the queue was empty, nothing was shed, and success was 100%.
- During the slowdown the admit line drops to 3 waiting, and success stays near zero. A request that is admitted still takes 320 ms, which is already past the 200 ms attempt timeout.
- After the trigger the queue sits on the threshold of 40 instead of filling to 500. Just under 60% of attempts are refused before they wait. The workers still serve the rest, and attempts per request stay at 3.94–3.95, so the retries keep the queue on that line.
- Success after the trigger is about 3%, close to Lab 05 and well below Lab 07. A request admitted when 39 are already waiting has an estimated wait of 195 ms, and then the 20 ms of service still has to happen. The attempt budget is spent before the response is likely to be written. Lab 07 discarded the old entries and served younger ones. This lab keeps a queue of requests that are already about as old as the caller's timeout.

## LESSON

Refusing work at the door holds the queue at the deadline. It does not remove the retries that pin the queue there, and a deadline equal to the whole attempt budget leaves no time for the service itself. On this stack that produced about 3% success. Discarding after the wait (Lab 07) did better and still did not recover. Cutting the retries (Lab 05's budget) is what brought the same load back to 100%.

## LIMITATIONS

- The Lab 05 and Lab 07 numbers were not re-run on the same day.
- Two runs, one threshold (200 ms), one load, one trigger. The estimate does not include the service time of the request being admitted, and it does not include how long the four in-service requests have left.
- A shed 503 is retried immediately. Not retrying a shed attempt was not tested.
- LIFO queueing was not tested.
- Service time is `time.sleep`, as in Lab 05. One frontend process.
