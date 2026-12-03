"""Cross-Cycle Memory's routes: the lessons (SIP-0110 §0.6, slice 3d), the typed records
(Appendix A, #2177), a unit's snapshot with its re-binding (Appendix A §3.7, #2179) and a lesson's
replay check (§5aw, #3205)."""

from squadops.api.routes.memory.lessons import router as memory_router
from squadops.api.routes.memory.records import router as memory_records_router
from squadops.api.routes.memory.replays import router as memory_replays_router
from squadops.api.routes.memory.snapshots import router as memory_snapshots_router

__all__ = [
    "memory_records_router",
    "memory_replays_router",
    "memory_router",
    "memory_snapshots_router",
]
