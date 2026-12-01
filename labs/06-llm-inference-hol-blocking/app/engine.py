"""Lab 06 engine: simulated OpenAI-compatible streaming inference server.

A fixed number of decode SLOTS stands in for an engine's max concurrent sequences
(e.g. vLLM max_num_seqs / KV-cache capacity). A request waits in one FIFO queue until
a slot is free, then holds that slot for prefill plus max_tokens decode steps. Long
generations therefore block short requests queued behind them (head-of-line blocking).

Simplification: each slot decodes at a fixed TPOT_MS per token, however many slots
are busy. Real engines batch decode steps, so per-token time grows with batch size.

POLICY (the lab variable):
  fifo       queue everything; generate every admitted request to completion, even
             after its client disconnected (the server never looks)
  cancel     same queue, but drop queued requests whose client has gone and stop
             decoding as soon as the client disconnects
  admission  cancel + reject with 429 when the token backlog ahead of the request
             predicts a queue wait above ADMIT_MAX_WAIT_S

POST /v1/chat/completions  (stream=true only; max_tokens sets the output length)
GET  /health, GET /stats
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from collections import deque
from dataclasses import dataclass, field

PORT = int(os.getenv("PORT", "8080"))
POLICY = os.getenv("POLICY", "fifo")
SLOTS = int(os.getenv("SLOTS", "8"))
TPOT_MS = float(os.getenv("TPOT_MS", "10"))
PREFILL_BASE_MS = float(os.getenv("PREFILL_BASE_MS", "10"))
PREFILL_MS_PER_1K = float(os.getenv("PREFILL_MS_PER_1K", "20"))
ADMIT_MAX_WAIT_S = float(os.getenv("ADMIT_MAX_WAIT_S", "1.0"))
MAX_TOKENS_LIMIT = 4096
MAX_BODY = 1 << 20

if POLICY not in {"fifo", "cancel", "admission"}:
    raise SystemExit(f"POLICY must be fifo, cancel or admission, got {POLICY!r}")

CANCELS = POLICY in {"cancel", "admission"}


@dataclass(eq=False)
class Job:
    max_tokens: int
    prompt_tokens: int
    arrived: float = field(default_factory=time.monotonic)
    remaining: int = 0
    gone: asyncio.Event = field(default_factory=asyncio.Event)
    out: asyncio.Queue[str | None] = field(default_factory=asyncio.Queue)

    def __post_init__(self) -> None:
        self.remaining = self.max_tokens

    def service_s(self) -> float:
        prefill = PREFILL_BASE_MS + PREFILL_MS_PER_1K * self.prompt_tokens / 1000
        return (prefill + TPOT_MS * self.remaining) / 1000


queue: deque[Job] = deque()
queue_ready = asyncio.Condition()
running: set[Job] = set()
stats = {
    "admitted_total": 0,
    "rejected_429_total": 0,
    "completed_total": 0,
    "dropped_in_queue_total": 0,
    "cancelled_running_total": 0,
    "tokens_delivered_total": 0,
    "tokens_wasted_total": 0,
}


def predicted_wait_s() -> float:
    """Fluid estimate of a new request's queue wait: work ahead spread over SLOTS."""
    if len(running) + len(queue) < SLOTS:
        return 0.0
    backlog = sum(j.service_s() for j in queue) + sum(j.service_s() for j in running)
    return backlog / SLOTS


async def worker() -> None:
    while True:
        async with queue_ready:
            await queue_ready.wait_for(lambda: bool(queue))
            job = queue.popleft()
        if CANCELS and job.gone.is_set():
            stats["dropped_in_queue_total"] += 1
            continue
        running.add(job)
        try:
            prefill = PREFILL_BASE_MS + PREFILL_MS_PER_1K * job.prompt_tokens / 1000
            # Pace against absolute deadlines: per-call sleep overshoot (~1.6 ms per
            # 10 ms token, measured) would otherwise accumulate and cut capacity.
            t = time.monotonic() + prefill / 1000
            await asyncio.sleep(max(0.0, t - time.monotonic()))
            while job.remaining > 0:
                if CANCELS and job.gone.is_set():
                    stats["cancelled_running_total"] += 1
                    break
                t += TPOT_MS / 1000
                await asyncio.sleep(max(0.0, t - time.monotonic()))
                job.remaining -= 1
                if job.gone.is_set():
                    stats["tokens_wasted_total"] += 1
                else:
                    stats["tokens_delivered_total"] += 1
                    job.out.put_nowait("tok ")
            else:
                stats["completed_total"] += 1
        finally:
            running.discard(job)
            job.out.put_nowait(None)


def _response(code: int, reason: str, payload: dict, extra: str = "") -> bytes:
    body = json.dumps(payload).encode()
    head = (
        f"HTTP/1.1 {code} {reason}\r\nContent-Type: application/json\r\n"
        f"Content-Length: {len(body)}\r\nConnection: close\r\n{extra}\r\n"
    )
    return head.encode() + body


def _chunk(
    content: str | None, finish: str | None = None, usage: dict | None = None
) -> bytes:
    delta = {} if content is None else {"content": content}
    payload: dict = {"id": "lab06", "object": "chat.completion.chunk"}
    if usage is None:
        payload["choices"] = [{"index": 0, "delta": delta, "finish_reason": finish}]
    else:
        payload["choices"] = []
        payload["usage"] = usage
    return f"data: {json.dumps(payload)}\n\n".encode()


def snapshot() -> dict:
    return {
        **stats,
        "policy": POLICY,
        "slots": SLOTS,
        "queued": len(queue),
        "running": len(running),
        "running_long": sum(1 for j in running if j.max_tokens >= 256),
        "predicted_wait_s": round(predicted_wait_s(), 3),
    }


async def read_request(reader: asyncio.StreamReader) -> tuple[str, str, bytes]:
    head = await reader.readuntil(b"\r\n\r\n")
    lines = head.decode("latin-1").split("\r\n")
    method, path, _ = lines[0].split(" ", 2)
    length = 0
    for line in lines[1:]:
        name, _, value = line.partition(":")
        if name.strip().lower() == "content-length":
            length = int(value.strip())
    if length > MAX_BODY:
        raise ValueError("body too large")
    body = await reader.readexactly(length) if length else b""
    return method, path.split("?", 1)[0], body


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        try:
            method, path, body = await asyncio.wait_for(
                read_request(reader), timeout=10
            )
        except (
            ValueError,
            asyncio.IncompleteReadError,
            asyncio.LimitOverrunError,
            TimeoutError,
        ):
            writer.write(_response(400, "Bad Request", {"error": "malformed request"}))
            return
        if method == "GET" and path == "/health":
            writer.write(_response(200, "OK", {"status": "ok", "policy": POLICY}))
        elif method == "GET" and path == "/stats":
            writer.write(_response(200, "OK", snapshot()))
        elif method == "POST" and path == "/v1/chat/completions":
            await completions(reader, writer, body)
        else:
            writer.write(_response(404, "Not Found", {"error": "not found"}))
    finally:
        with contextlib.suppress(Exception):
            await writer.drain()
            writer.close()
            await writer.wait_closed()


async def completions(
    reader: asyncio.StreamReader, writer: asyncio.StreamWriter, body: bytes
) -> None:
    try:
        req = json.loads(body)
        max_tokens = int(req.get("max_tokens", 16))
        messages = req.get("messages", [])
        prompt_chars = sum(len(str(m.get("content", ""))) for m in messages)
        include_usage = bool((req.get("stream_options") or {}).get("include_usage"))
        if not req.get("stream") or not 1 <= max_tokens <= MAX_TOKENS_LIMIT:
            raise ValueError
    except (ValueError, TypeError, AttributeError):
        writer.write(
            _response(
                400,
                "Bad Request",
                {"error": "need stream=true and 1<=max_tokens<=4096"},
            )
        )
        return

    job = Job(max_tokens=max_tokens, prompt_tokens=max(1, prompt_chars // 4))
    if POLICY == "admission":
        wait = predicted_wait_s()
        if wait > ADMIT_MAX_WAIT_S:
            stats["rejected_429_total"] += 1
            writer.write(
                _response(
                    429,
                    "Too Many Requests",
                    {"error": "overloaded", "predicted_wait_s": round(wait, 2)},
                    extra="Retry-After: 1\r\n",
                )
            )
            return

    stats["admitted_total"] += 1

    async def watch_disconnect() -> None:
        # The client sends nothing after the body, so EOF here means it hung up.
        with contextlib.suppress(Exception):
            await reader.read(1)
        job.gone.set()

    watcher = asyncio.create_task(watch_disconnect())
    async with queue_ready:
        queue.append(job)
        queue_ready.notify()

    sent = 0
    try:
        writer.write(
            b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
            b"Cache-Control: no-cache\r\nConnection: close\r\n\r\n"
        )
        await writer.drain()
        while True:
            token = await job.out.get()
            if token is None:
                break
            if job.gone.is_set():
                continue
            writer.write(_chunk(token))
            await writer.drain()
            sent += 1
        if not job.gone.is_set():
            writer.write(_chunk(None, finish="stop" if sent == max_tokens else "abort"))
            if include_usage:
                usage = {
                    "prompt_tokens": job.prompt_tokens,
                    "completion_tokens": sent,
                    "total_tokens": job.prompt_tokens + sent,
                }
                writer.write(_chunk(None, usage=usage))
            writer.write(b"data: [DONE]\n\n")
    except (ConnectionError, OSError):
        job.gone.set()
        # Drain so a fifo worker never blocks on this job's output queue.
        while await job.out.get() is not None:
            pass
    finally:
        watcher.cancel()


async def main() -> None:
    for _ in range(SLOTS):
        asyncio.create_task(worker())
    server = await asyncio.start_server(
        handle, os.getenv("BIND_HOST", ""), PORT, backlog=1024
    )
    print(
        f"engine: policy={POLICY} slots={SLOTS} tpot_ms={TPOT_MS} "
        f"admit_max_wait_s={ADMIT_MAX_WAIT_S}",
        flush=True,
    )
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
