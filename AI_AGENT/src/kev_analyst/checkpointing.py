"""Phase 3: checkpointers, the graph's memory between steps, turns and processes.

A checkpointer saves the full state after every super-step, keyed by thread_id. That gives:
  * multi-turn memory: the next invoke on the same thread_id starts from the saved messages
  * resuming: a new process can load the thread and continue
  * time travel: get_state_history lists every saved step
  * interrupts (Phase 6): a paused run waits in the checkpoint until resumed

InMemorySaver  - a dict in this process. Tests and demos. Gone on exit.
SqliteSaver    - one local file. Survives restarts, single machine, one writer at a time.
Postgres       - production (langgraph-checkpoint-postgres, not installed here): many app
                 replicas share it, concurrent writers, backups, retention jobs, HA.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.checkpoint.sqlite import SqliteSaver

from kev_analyst.db import DATA_DIR

CHECKPOINT_DB = DATA_DIR / "checkpoints.db"  # git-ignored by the *.db rule


def memory_checkpointer() -> InMemorySaver:
    return InMemorySaver()


def sqlite_checkpointer(path: Path = CHECKPOINT_DB) -> SqliteSaver:
    """A SqliteSaver on a file. check_same_thread=False because LangGraph may touch the saver
    from a worker thread; SqliteSaver serialises access with its own lock.
    The caller owns the connection: call .conn.close() when done (or use the context form
    `with SqliteSaver.from_conn_string(str(path)) as saver:`)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    saver = SqliteSaver(sqlite3.connect(path, check_same_thread=False))
    saver.setup()  # create tables now, not lazily on the first write
    return saver
