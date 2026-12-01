# Lab 06: Head-of-Line Blocking in a Streaming Inference Server

## QUESTION

An inference server has a fixed number of decode slots, shared by short chat requests and a minority of long generations. Clients give up if the first token is late. During a 15-second traffic burst, and after it, how many requests actually get a timely first token? How much does that change if the server (a) stops working for clients that have left, or (b) also refuses work it predicts it cannot start in time?

## HYPOTHESIS

- **fifo** (queue everything, always generate to completion): during the burst the queue fills with requests whose clients will give up before they start. The server still generates them, so the queue drains only at spare capacity, and short requests keep missing their deadline long after the burst.
- **cancel** (drop queued requests whose client left, stop decoding on disconnect): no capacity is spent on departed clients, so the queue clears quickly after the burst.
- **admission** (cancel, plus 429 when the predicted queue wait exceeds 1 s): admitted requests start almost immediately. Some requests are rejected instead of timing out.

Throughout, short requests should see head-of-line blocking whenever all slots are held by long generations.

## SETUP

Stdlib Python in one image (`python:3.12-slim`, non-root, read-only root filesystem, all capabilities dropped, 1 CPU / 256 MiB per container).

- **Engine** ([`app/engine.py`](app/engine.py)): OpenAI-compatible `POST /v1/chat/completions` with SSE streaming (`stream_options.include_usage` supported).
  - **Slots:** 8 decode slots stand in for an engine's maximum concurrent sequences (for example, vLLM `max_num_seqs` or KV-cache capacity). A request waits in one FIFO queue until a slot is free, then holds it for prefill (10 ms + 20 ms per 1k prompt tokens) plus `max_tokens` × 10 ms decode.
  - **Pacing:** tokens are scheduled against absolute deadlines. Measured per-token time is 10.00 ms (see *Discarded run*).
  - **Disconnects:** detected by EOF on the request socket.
  - **Model limit:** a slot's decode speed does not depend on how many other slots are busy. Real engines batch decode steps, so per-token time grows with batch size.
- **Client** ([`app/loadclient.py`](app/loadclient.py)): open-loop Poisson arrivals.
  - **Rate:** 3 req/s, rising to 6 req/s for t=20–35 s, over a 90 s run.
  - **Mix:** 85% short (256 prompt tokens, 64 output) and 15% long (1024 prompt, 1024 output).
  - **Seeding:** arrivals are seeded per trial, so all three policies in a trial see the identical schedule.
  - **Capacity:** mean slot time is 2.10 s per request, so capacity is about 3.8 req/s. Base load is about 79% of it; the burst is about 158%.
  - **Deadlines:** a client closes the connection if no content token arrives within **3 s (short)** or **10 s (long)**.
- **Runner** ([`run-experiment.sh`](run-experiment.sh)): fresh engine per trial; checks that `/health` reports the expected policy; samples `/stats` every second. [`summarize.py`](summarize.py) writes [`results/`](results/).

**Good** means the request completed and its first token met the SLO: **≤ 1 s for short, ≤ 5 s for long**. Phases use each request's scheduled send time: before the burst (t=0–20 s), burst (t=20–35 s) and after it (t=35–90 s).

```bash
cd labs/06-llm-inference-hol-blocking
make run-fifo RUN=1        # also run-cancel, run-admission; RUN=N uses seed 5+N
make down
```

## VARIABLE

`POLICY` on the engine: `fifo` | `cancel` | `admission`. Slots, token timing, load, mix, deadlines and the arrival schedule are identical across policies within a trial.

| Policy | Queued request whose client left | Running request whose client left | New request when predicted wait > 1 s |
|---|---|---|---|
| `fifo` | still started and generated | generated to the end | queued |
| `cancel` | dropped when it reaches the head | stopped at the next token | queued |
| `admission` | dropped | stopped | `429` + `Retry-After: 1` |

The admission estimate is the fluid backlog: once all slots are busy, the remaining service time of queued and running requests, divided by 8.

## METRIC

- Good requests by class and phase, and overall goodput (good requests per second).
- Short-request TTFT p50/p99 over requests that received a first token.
- Recovery: seconds after the burst until a 5 s window of short requests is ≥ 90% good.
- Tokens the engine generated for clients that had already disconnected (wasted).

## RESULT

Two trials per policy (seed 6: 315 requests, 56 long; seed 7: 341 requests, 51 long). Sends were never more than 0.056 s behind schedule.

**Overall**

| Policy | Trial | Good (all) | Goodput | Short good | Long good | 429s | Wasted tokens | Short recovery after burst |
|---|---|---|---|---|---|---|---|---|
| fifo | 1 | 25.4% | 0.89/s | 62/259 | 18/56 | 0 | 22,720 (30.7%) | not within 55 s |
| fifo | 2 | 33.1% | 1.26/s | 81/290 | 32/51 | 0 | 11,456 (16.2%) | 50 s |
| cancel | 1 | 44.8% | 1.57/s | 86/259 | 55/56 | 0 | 1 | 35 s |
| cancel | 2 | 56.0% | 2.12/s | 140/290 | 51/51 | 0 | 1 | 18 s |
| admission | 1 | 70.2% | 2.46/s | 178/259 | 43/56 | 94 | 0 | 21 s |
| admission | 2 | 78.9% | 2.99/s | 227/290 | 42/51 | 72 | 0 | 11 s |

**Short requests by phase** (good %, and TTFT p50 / p99 of those that got a first token)

| Policy | Trial | Before burst | Burst | After burst |
|---|---|---|---|---|
| fifo | 1 | 100% (0.028 / 0.784 s) | 12.2%, 63/74 abandoned | 0%, 132/132 abandoned |
| fifo | 2 | 100% (0.029 / 0.847 s) | 1.2%, 79/81 abandoned | 12.2% (1.45 / 2.98 s) |
| cancel | 1 | 100% (0.029 / 0.783 s) | 12.2%, 54/74 abandoned | 18.2% (1.88 / 2.99 s) |
| cancel | 2 | 100% (0.029 / 0.848 s) | 1.2%, 26/81 abandoned | 52.4% (0.56 / 2.98 s) |
| admission | 1 | 90.6%, 5/53 rejected (0.029 / 0.058 s) | 41.9%, 43/74 rejected (0.029 / 0.030 s) | 75.0%, 33/132 rejected (0.028 / 0.044 s) |
| admission | 2 | 82.3%, 11/62 rejected (0.028 / 0.038 s) | 77.8%, 18/81 rejected (0.028 / 0.034 s) | 76.9%, 34/147 rejected (0.028 / 0.031 s) |

**Engine counters:**
- `cancel` dropped 101 and 56 queued requests whose clients had left, and stopped 2 running ones in each trial.
- `fifo` peaked at 42 and 41 queued requests, `cancel` at 33 and 30.
- `admission`'s queue was 0 in every 1 s sample.

**Discarded run.** The first `fifo` trial used plain `asyncio.sleep(0.010)` per token. It measured 11.64 ms per token, which cut capacity to about 3.3 req/s and put the base load at about 91% instead of 79%. The engine now paces against absolute deadlines (10.00 ms measured), and all results above are from that version.

## INTERPRETATION

- **Head-of-line blocking is visible before any overload.** At 79% load all three policies served every short request before the burst (except `admission`'s rejections), but short TTFT p99 was 0.78–0.85 s against a p50 of 0.03 s. A short request needs about 0.66 s of slot time; when one arrives while all 8 slots are held, it waits for the next slot to free, and with long generations holding several slots for 10 s each, that wait can approach a second.
- **`fifo` serves the queue, not the users.** Every short request in the burst whose first token was more than 3 s away was abandoned, but the engine still started it and generated all 64 tokens. In trial 1, 30.7% of all generated tokens went to closed sockets. Because abandoned work still occupied slots, the backlog drained only at the 0.8 req/s of spare capacity. Short requests did not recover within the 55 s observed (trial 1) or took 50 s (trial 2).
- **`cancel` fixes the waste, but not the blocking.** Wasted tokens went to ~0, and long requests became almost perfectly served (106 of 107 good). Short requests improved less than expected (33% and 48% good), with recovery of 35 s and 18 s. Their 3 s deadline is far shorter than a long request's 10 s service time, so a queue holding a few long requests is too slow for short requests even when no work is wasted. Cancellation stops waste; it doesn't change who waits behind whom.
- **`admission` protects the requests it admits.** No admitted short request waited (TTFT p99 ≤ 0.058 s in every phase), and goodput was the highest (2.46 and 2.99 good/s). The price was 72–94 rejections per run. 6 and 12 of them came before the burst, at 79% load, when every request would have been good under `fifo`.
- **The admission estimate is too pessimistic.** The fluid estimate assumes the backlog spreads evenly over all slots. The real wait for one new request is until the *first* slot frees, which is often a short job 0.1–0.6 s from finishing. So with two or three long generations running, the estimate exceeds 1 s while the true wait is well under it, and requests get rejected unnecessarily. Recovery after the burst (21 s and 11 s) is probably limited by the same thing, since long requests admitted during the burst keep the estimate high until they finish. I did not log the estimate per rejected request, so this is not verified.

## LESSON

Three separate controls, three separate effects:
- **Cancellation on disconnect** is free and should be the default: it removes work nobody will read.
- **Admission control** turns timeouts into fast, retryable 429s and keeps TTFT flat. But it is only as good as its wait estimate, and a pessimistic one rejects traffic the server could have served.
- **Neither removes head-of-line blocking.** Short requests still compete for the same slots as 10-second generations. That needs a scheduling change, which this lab did not test: separate queues or reserved slots per request class, or an engine that interleaves decode steps across all sequences (continuous batching).

## LIMITATIONS

- The engine is a simulation: fixed per-token time per slot, no batching effects, no KV-cache memory model, no preemption. Absolute numbers apply to this model only; the mechanisms (waste from abandoned work, FIFO blocking behind long requests, estimator error) are what transfer.
- Two trials per policy, with different arrival seeds. Trial-to-trial differences are large (for example, `cancel` short recovery 35 s vs. 18 s), so read the direction and size of the differences between policies, not exact values.
- Clients never retry after a 429. With retries, `admission`'s rejections would come back as load (see Lab 05).
- One 1-CPU engine container and one client container on a laptop (OrbStack). Client lateness was ≤ 0.056 s, and token pacing was checked at 10.00 ms.
