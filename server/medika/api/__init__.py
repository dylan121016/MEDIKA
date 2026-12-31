"""HTTP routers, one file per group in design §7. Per-file owners: docs/architecture.md.

Each owner replaces the ``stub(...)`` bodies in their file. Reach services with the
helpers in ``medika.api.deps``; they answer 501 when a service is not built yet.
"""

from medika.api import ask, imports, members, models, records, status, visits

ROUTERS = [
    status.router,
    models.router,
    members.router,
    records.router,
    imports.router,
    ask.router,
    visits.router,
]
