"""The fan-out rides out a NATS error in the middle of a window (R1, HA smoke run 47674321457).

Losing a node can move the `realtime__fanout` consumer's leader while the fan-out is gathering a
window. The fetch that fills the window then raises (ServiceUnavailableError), which used to end
the worker; it then took longer than the HA smoke's 90 s to come back. Now the messages already
gathered are sent and acked once, the bus is marked down, and the next long poll backs off.
A message whose ack failed comes back after ack_wait and is published again: at least once,
never lost. A repeat is harmless (rule c: screens refetch by ID) and is often deduplicated by the
idempotency key (test_fanout_units.test_idempotency_key_depends_on_the_events_not_the_attempt),
though not when the redelivered event lands in a window with other events for its channel.
"""

import asyncio
from typing import Any

import nats.errors
import nats.js.errors

from app.shared.events import BusNames
from app.shared.realtime import RealtimeRegistry
from tests.test_fanout_units import FakeCentrifugo, fanout
from workers.consumers.runner import RetryPolicy
from workers.realtime_fanout.runner import FanoutRunner
from workers.resilience import Connectivity


class FakeMessage:
    def __init__(self, name: str) -> None:
        self.name = name
        self.acks = 0

    async def ack(self) -> None:
        self.acks += 1


class FakeSubscription:
    """Hands out the scripted answers in turn: a list of messages, or an error to raise."""

    def __init__(self, answers: list[Any], stop: asyncio.Event) -> None:
        self.answers = answers
        self.stop = stop
        self.calls = 0

    async def fetch(self, batch: int, timeout: float) -> list[FakeMessage]:  # noqa: ASYNC109 - nats-py's signature
        del batch, timeout
        self.calls += 1
        if not self.answers:
            self.stop.set()  # nothing more: let run() end
            raise nats.errors.TimeoutError
        answer = self.answers.pop(0)
        if isinstance(answer, BaseException):
            raise answer
        return list(answer)

    async def unsubscribe(self) -> None:
        return None


def _runner(connectivity: Connectivity) -> FanoutRunner:
    engine, _, _ = fanout(FakeCentrifugo())
    return FanoutRunner(
        registry=RealtimeRegistry(),
        fanout=engine,
        database=None,  # type: ignore[arg-type]  # process_window is replaced below
        window=0.2,
        js=None,  # type: ignore[arg-type]  # the subscription is already open
        names=BusNames(),
        retry=RetryPolicy(max_attempts=3, initial=1, maximum=5),
        ack_wait=30,
        connectivity=connectivity,
    )


async def test_a_leader_move_mid_window_sends_the_gathered_once_and_never_ends_the_worker() -> None:
    stop = asyncio.Event()
    connectivity = Connectivity(give_up_after=60)
    runner = _runner(connectivity)
    first, second, later = FakeMessage("a"), FakeMessage("b"), FakeMessage("c")
    subscription = FakeSubscription(
        [
            [first, second],  # the long poll's first answer
            nats.js.errors.ServiceUnavailableError(),  # the leader moved while filling the window
            [later],  # the next window, once the bus answers again
        ],
        stop,
    )
    processed: list[list[str]] = []

    async def process_window(messages: list[Any]) -> None:
        processed.append([m.name for m in messages])
        for message in messages:
            await message.ack()

    runner.process_window = process_window  # type: ignore[method-assign]
    runner._subscription = subscription  # type: ignore[assignment]  # noqa: SLF001 - already subscribed

    await asyncio.wait_for(runner.run(stop), timeout=10)  # returns: the worker never crashed

    # The window gathered before the error is sent once; nothing is lost and nothing repeats.
    assert processed == [["a", "b"], ["c"]]
    assert (first.acks, second.acks, later.acks) == (1, 1, 1)
    # The bus was marked down at the error and up again at the next answer.
    assert "bus" not in connectivity._down_since  # noqa: SLF001 - the outage is over


async def test_the_error_marks_the_bus_down_until_the_next_answer() -> None:
    stop = asyncio.Event()
    connectivity = Connectivity(give_up_after=60)
    runner = _runner(connectivity)
    runner._stop = stop  # noqa: SLF001 - collect() alone, outside run()
    subscription = FakeSubscription(
        [[FakeMessage("a")], nats.js.errors.ServiceUnavailableError()], stop
    )
    gathered = await runner.collect(subscription)  # type: ignore[arg-type]
    assert [getattr(m, "name", None) for m in gathered] == ["a"]
    assert "bus" in connectivity._down_since  # noqa: SLF001 - readiness reports the outage
