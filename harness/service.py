import asyncio
import logging
import sqlite3
import threading

from .model import Invalid, validate_plan


LOG = logging.getLogger(__name__)
RUN_TIMEOUT = 60
LEASE_SECONDS = RUN_TIMEOUT + 15


class Service:
    def __init__(self, store, runner):
        self.store = store
        self.runner = runner
        self.stop = threading.Event()
        self.threads = [
            threading.Thread(target=self._loop, args=(self.store.fire_timers,), name="scheduler", daemon=True),
            threading.Thread(target=self._loop, args=(self.work_once,), name="worker", daemon=True),
        ]

    def start(self):
        for thread in self.threads:
            thread.start()

    def _loop(self, tick):
        while not self.stop.is_set():
            try:
                immediate = tick()
            except sqlite3.OperationalError as error:
                LOG.warning("%s SQLite operation failed (%s)", threading.current_thread().name, type(error).__name__)
                immediate = False
            if not immediate:
                self.stop.wait(0.35)

    async def _plan(self, event):
        memory = self.store.runner_memory()
        request = {key: event[key] for key in ("id", "source", "prompt")}
        raw = await asyncio.wait_for(self.runner.run(request, memory), timeout=RUN_TIMEOUT)
        return validate_plan(raw)

    def work_once(self):
        event = self.store.claim(self.runner.name, LEASE_SECONDS)
        if event is None:
            return False
        try:
            plan = asyncio.run(self._plan(event))
        except sqlite3.OperationalError:
            raise
        except (Invalid, TimeoutError) as error:
            LOG.warning("Event %s runner result rejected (%s)", event["id"], type(error).__name__)
            self.store.finish(event, error="The runner timed out or returned an invalid plan.")
        except Exception as error:
            LOG.warning("Event %s runner failed (%s)", event["id"], type(error).__name__)
            self.store.finish(event, error="The runner failed. Check the runner configuration and server logs.")
        else:
            if not self.store.finish(event, plan=plan):
                LOG.warning("Event %s finished after its lease expired", event["id"])
        return True
