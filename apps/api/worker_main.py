"""
ARQ worker entry point.

Run the background job worker with::

    python worker_main.py

Or inside Docker via the ``worker`` service in docker-compose.yml::

    command: python worker_main.py

The worker connects to Redis (configured via ``REDIS_URL`` env var),
registers all job functions defined in ``WorkerSettings.functions``, and
begins polling for jobs.

Requirements: 19.1, 19.3
"""

from arq import run_worker

from app.core.worker import WorkerSettings

if __name__ == "__main__":
    run_worker(WorkerSettings)
