import json, time, uuid
from pathlib import Path
from typing import Any, Optional

class JsonlTrajectory:
    """Append-only JSONL trajectory writer. Keep raw trajectories immutable."""
    def __init__(
        self,
        directory="data/trajectories",
        metadata=None,
        run_id: Optional[str] = None,
        filename: Optional[str] = None,
    ):
        self.run_id = run_id or str(uuid.uuid4())
        name = filename or f"{self.run_id}.jsonl"
        self.path = Path(directory) / name
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.write({"type": "metadata", "run_id": self.run_id,
                    "created_unix": time.time(), **(metadata or {})})

    def write(self, record: dict[str, Any]):
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")

    def event(self, event_type: str, **fields):
        self.write({"type": event_type, "unix_time": time.time(), **fields})
