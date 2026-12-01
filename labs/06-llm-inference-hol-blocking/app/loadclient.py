"""Lab 06 open-loop streaming client.

Arrivals are Poisson with a seeded RNG, so every policy sees the identical schedule:
BASE_RPS for the whole run, BURST_RPS between BURST_AT_S and BURST_AT_S + BURST_S.
Each request is short (SHORT_TOKENS output) or, with probability LONG_SHARE, long.

A client abandons (closes the socket) if no content token arrives within its
first-token deadline, like a user giving up on a spinner. Output: one JSON header line
with start_epoch, then one JSON line per request.
"""

from __future__ import annotations

import asyncio
import json
import os
import random
import sys
import time
from urllib.parse import urlparse

TARGET = urlparse(os.getenv("TARGET_URL", "http://engine:8080/v1/chat/completions"))
DURATION_S = float(os.getenv("DURATION_S", "90"))
BASE_RPS = float(os.getenv("BASE_RPS", "3.0"))
BURST_RPS = float(os.getenv("BURST_RPS", "6.0"))
BURST_AT_S = float(os.getenv("BURST_AT_S", "20"))
BURST_S = float(os.getenv("BURST_S", "15"))
LONG_SHARE = float(os.getenv("LONG_SHARE", "0.15"))
SHORT_TOKENS = int(os.getenv("SHORT_TOKENS", "64"))
LONG_TOKENS = int(os.getenv("LONG_TOKENS", "1024"))
SHORT_PROMPT_CHARS = int(os.getenv("SHORT_PROMPT_CHARS", "1024"))
LONG_PROMPT_CHARS = int(os.getenv("LONG_PROMPT_CHARS", "4096"))
SHORT_FIRST_TOKEN_DEADLINE_S = float(os.getenv("SHORT_FIRST_TOKEN_DEADLINE_S", "3"))
LONG_FIRST_TOKEN_DEADLINE_S = float(os.getenv("LONG_FIRST_TOKEN_DEADLINE_S", "10"))
TOTAL_TIMEOUT_S = float(os.getenv("TOTAL_TIMEOUT_S", "60"))
SEED = int(os.getenv("SEED", "6"))


def schedule() -> list[tuple[float, str]]:
    rng = random.Random(SEED)  # noqa: S311 - reproducible load, not crypto
    t, out = 0.0, []
    while True:
        rate = BURST_RPS if BURST_AT_S <= t < BURST_AT_S + BURST_S else BASE_RPS
        t += rng.expovariate(rate)
        if t >= DURATION_S:
            return out
        out.append((t, "long" if rng.random() < LONG_SHARE else "short"))


async def one(req_id: int, offset: float, kind: str, start: float) -> dict:
    await asyncio.sleep(max(0.0, start + offset - time.monotonic()))
    sent = time.monotonic()
    max_tokens = LONG_TOKENS if kind == "long" else SHORT_TOKENS
    deadline = (
        LONG_FIRST_TOKEN_DEADLINE_S if kind == "long" else SHORT_FIRST_TOKEN_DEADLINE_S
    )
    chars = LONG_PROMPT_CHARS if kind == "long" else SHORT_PROMPT_CHARS
    rec: dict = {
        "id": req_id,
        "kind": kind,
        "sched_s": round(offset, 3),
        "late_s": round(sent - start - offset, 3),
        "status": None,
        "outcome": None,
        "ttft_s": None,
        "e2e_s": None,
        "tokens": 0,
    }
    body = json.dumps(
        {
            "model": "sim",
            "stream": True,
            "max_tokens": max_tokens,
            "messages": [{"role": "user", "content": "x" * chars}],
        }
    ).encode()
    head = (
        f"POST {TARGET.path} HTTP/1.1\r\nHost: {TARGET.hostname}\r\n"
        f"Content-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    ).encode()
    writer = None
    try:
        reader, writer = await asyncio.wait_for(
            asyncio.open_connection(TARGET.hostname, TARGET.port or 80),
            timeout=deadline,
        )
        writer.write(head + body)
        await writer.drain()
        status_line = await asyncio.wait_for(reader.readline(), timeout=deadline)
        rec["status"] = int(status_line.split()[1])
        if rec["status"] != 200:
            rec["outcome"] = "rejected" if rec["status"] == 429 else "error"
            return rec
        while True:
            now = time.monotonic()
            if rec["ttft_s"] is None:
                budget = sent + deadline - now
                if budget <= 0:
                    rec["outcome"] = "abandoned"
                    return rec
            else:
                budget = sent + TOTAL_TIMEOUT_S - now
            line = await asyncio.wait_for(reader.readline(), timeout=max(budget, 0.001))
            if not line:
                rec["outcome"] = "truncated"
                return rec
            if not line.startswith(b"data: "):
                continue
            data = line[6:].strip()
            if data == b"[DONE]":
                rec["outcome"] = "ok"
                rec["e2e_s"] = round(time.monotonic() - sent, 4)
                return rec
            chunk = json.loads(data)
            choices = chunk.get("choices") or [{}]
            if choices[0].get("delta", {}).get("content"):
                if rec["ttft_s"] is None:
                    rec["ttft_s"] = round(time.monotonic() - sent, 4)
                rec["tokens"] += 1
    except TimeoutError:
        rec["outcome"] = "abandoned" if rec["ttft_s"] is None else "timeout"
        return rec
    except (OSError, ValueError, IndexError) as exc:
        rec["outcome"] = "error"
        rec["error"] = type(exc).__name__
        return rec
    finally:
        if writer is not None:
            writer.close()


async def main() -> None:
    plan = schedule()
    start = time.monotonic()
    print(
        json.dumps(
            {
                "start_epoch": time.time(),
                "requests": len(plan),
                "long": sum(1 for _, k in plan if k == "long"),
                "seed": SEED,
            }
        ),
        flush=True,
    )
    tasks = [asyncio.create_task(one(i, t, k, start)) for i, (t, k) in enumerate(plan)]
    for task in asyncio.as_completed(tasks):
        print(json.dumps(await task), flush=True)


if __name__ == "__main__":
    asyncio.run(main())
    sys.exit(0)
