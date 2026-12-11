import asyncio
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import TypeVar


T = TypeVar("T")


class InferenceExecutor:
    """Runs synchronous inference with fixed workers and retained cancellation slots."""

    def __init__(self, max_concurrency: int) -> None:
        if type(max_concurrency) is not int or max_concurrency < 1:
            raise ValueError("max_concurrency must be a positive integer")
        self._semaphore = asyncio.Semaphore(max_concurrency)
        self._executor = ThreadPoolExecutor(
            max_workers=max_concurrency,
            thread_name_prefix="ml-inference",
        )
        self._futures: set[asyncio.Future] = set()
        self._closed = False

    async def run(self, operation: Callable[[], T], /) -> T:
        if self._closed:
            raise RuntimeError("inference executor is closed")
        await self._semaphore.acquire()
        loop = asyncio.get_running_loop()
        future = loop.run_in_executor(self._executor, operation)
        self._futures.add(future)
        release_here = True
        try:
            return await asyncio.shield(future)
        except asyncio.CancelledError:
            release_here = False

            def release_when_finished(completed: asyncio.Future) -> None:
                self._futures.discard(completed)
                self._semaphore.release()

            future.add_done_callback(release_when_finished)
            raise
        finally:
            if release_here:
                self._futures.discard(future)
                self._semaphore.release()

    async def close(self, timeout: float) -> int:
        self._closed = True
        pending = tuple(self._futures)
        if pending:
            _done, remaining = await asyncio.wait(pending, timeout=timeout)
        else:
            remaining = set()
        self._executor.shutdown(wait=not remaining, cancel_futures=True)
        return len(remaining)
