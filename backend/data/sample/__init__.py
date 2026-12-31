"""Sample data for every page, so each screen shows realistic content instead of an empty state.

Layered on top of the fixture demo (``data.hydrate``): the register (labs, people, theses, instruments) and the five
reference insights come from there; this package adds the rest — more insights, reports, prices, lab KPIs, talent
moves, runs, schedules, tasks, evals, notifications, …

    python -m data.sample            # DATABASE_URL must point at the target database

Conventions every area module follows:

* ``seed(db, now) -> dict`` writes its rows in the given session and returns counts; the runner commits.
* Every primary key the module creates starts with ``smp`` (``smp_ins_01``, ``smp_run_03``…), so ``clear(db)``
  deletes exactly the sample rows and re-running is idempotent. Rows keyed by natural keys (price bars, features)
  are tagged with ``source``/``producer`` = ``"sample"`` instead.
* Timestamps are relative to ``now`` (spread over the last ~90 days, a few in the future for schedules), so the
  default "live" views show the data without setting as-of.
* Only entity ids that exist in the register are referenced (``lab:openai``, ``thesis:T1``, ``IREN``…).
* Free text is marked as sample where a page shows provenance (``meta.sample = true`` or "(sample)" in notes).
"""

from __future__ import annotations

AREAS = ("intel", "signals", "system")
