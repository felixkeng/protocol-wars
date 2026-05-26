import asyncio
from datetime import datetime
from typing import Optional

# ─────────────────────────────────────────
# LOG BROADCASTER
#
# This is a simple pub/sub system — in memory, no Redis needed yet.
# Any part of the server calls log() to emit a message.
# The log page subscribes and receives every message instantly via WebSocket.
#
# Think of it as a mini message queue — producers (routes) publish,
# consumers (log page WebSocket) receive. Same concept as Redis Pub/Sub,
# just in-process. When we get to the real message queue section you'll
# recognize this pattern immediately.
# ─────────────────────────────────────────

# All currently connected log page WebSocket clients
_subscribers: list[asyncio.Queue] = []

# Full log history — so if you open the log page late, you see past messages
_history: list[dict] = []


def _make_entry(level: str, protocol: str, direction: str, message: str) -> dict:
    """Build a structured log entry."""
    return {
        "time": datetime.now().strftime("%H:%M:%S"),
        "level": level,        # INFO, WARN, ERROR
        "protocol": protocol,  # REST, WS, GRPC, GRAPHQL, ENGINE, SYSTEM
        "direction": direction, # →  (incoming) ← (outgoing) or "" (internal)
        "message": message,
    }


LOG_FILE = "server.log"

async def log(
    message: str,
    protocol: str = "SYSTEM",
    direction: str = "",
    level: str = "INFO"
):
    entry = _make_entry(level, protocol, direction, message)
    _history.append(entry)

    if len(_history) > 500:
        _history.pop(0)

    # Write to file so logs persist across browser opens
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(f"[{entry['time']}] {entry['level']} [{entry['protocol']}] {entry['direction']} {entry['message']}\n")

    # Push to all connected log page clients
    dead = []
    for queue in _subscribers:
        try:
            queue.put_nowait(entry)
        except asyncio.QueueFull:
            dead.append(queue)

    for queue in dead:
        _subscribers.remove(queue)


def subscribe() -> asyncio.Queue:
    """
    Register a new log page WebSocket client.
    Returns a queue — the WebSocket handler reads from this queue
    and forwards each entry to the browser.
    """
    queue: asyncio.Queue = asyncio.Queue(maxsize=100)
    _subscribers.append(queue)
    return queue


def unsubscribe(queue: asyncio.Queue):
    """Remove a log page client when they disconnect."""
    if queue in _subscribers:
        _subscribers.remove(queue)


def get_history() -> list[dict]:
    """Return all past log entries — sent to new subscribers on connect."""
    return list(_history)