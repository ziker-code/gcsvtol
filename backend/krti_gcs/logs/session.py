"""Log sesi GCS (PRD L-01, 8 - Keterlacakan).

Setiap perintah, upload, perubahan preset, event drop, dan STATUSTEXT dicatat dengan waktu
dalam format JSON Lines: logs/sessions/<YYYYMMDD-HHMMSS>.jsonl (satu file per sesi aplikasi).
"""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path


class SessionLog:
    def __init__(self, folder: Path):
        self.folder = folder / "sessions"
        self.folder.mkdir(parents=True, exist_ok=True)
        self.path = self.folder / f"{datetime.now().strftime('%Y%m%d-%H%M%S')}.jsonl"
        self._lock = threading.Lock()
        self.recent: deque[dict] = deque(maxlen=300)

    def write(self, kind: str, **data) -> dict:
        entry = {"t": time.time(), "time": datetime.now().isoformat(timespec="milliseconds"), "kind": kind, **data}
        line = json.dumps(entry, ensure_ascii=False, default=str)
        with self._lock:
            with self.path.open("a", encoding="utf-8") as f:
                f.write(line + "\n")
            self.recent.append(entry)
        return entry

    def tail(self, n: int = 100) -> list[dict]:
        return list(self.recent)[-n:]

    def list_files(self) -> list[str]:
        return sorted((p.name for p in self.folder.glob("*.jsonl")), reverse=True)
