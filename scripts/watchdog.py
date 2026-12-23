from __future__ import annotations

import time

from config.logging_config import get_logger
from affiliate.health import Watchdog, find_problems

log = get_logger(__name__)

CHECK_EVERY_S = 300


def main() -> None:
    started_at = time.time()
    watchdog = Watchdog()
    log.info("watchdog started")
    while True:
        time.sleep(CHECK_EVERY_S)
        now = time.time()
        try:
            watchdog.step(find_problems(started_at, now), now)
        except Exception:
            log.exception("health check failed")


if __name__ == "__main__":
    main()
