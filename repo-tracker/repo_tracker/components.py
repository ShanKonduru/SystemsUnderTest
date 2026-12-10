"""The parts the service and the CLI open together: the database (migrated), the event log, the code graph and the
vector index, as the settings switch them on."""

from __future__ import annotations

from dataclasses import dataclass

from repo_tracker.config import Settings
from repo_tracker.db import Database, open_database
from repo_tracker.graph import GraphStore
from repo_tracker.store import Store
from repo_tracker.vectors import VectorIndex, make_embedder


@dataclass
class Components:
    db: Database
    store: Store
    graph: GraphStore | None
    vectors: VectorIndex | None

    def close(self) -> None:
        if self.vectors is not None:
            self.vectors.embedder.close()
        self.db.close()


def open_components(settings: Settings, graph: bool | None = None, vectors: bool | None = None) -> Components:
    """graph/vectors: None = as the settings say (TRACKER_GRAPH, TRACKER_EMBED); vectors need the graph."""
    db = open_database(settings)
    use_graph = settings.graph_enabled if graph is None else graph
    use_vectors = use_graph and (settings.embed_enabled if vectors is None else vectors)
    try:
        index = VectorIndex(db, make_embedder(settings), settings.embed_batch) if use_vectors else None
    except Exception:
        db.close()
        raise
    return Components(db, Store(db), GraphStore(db) if use_graph else None, index)
