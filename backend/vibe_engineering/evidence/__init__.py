"""仅对已登记的合成运行归档和查证。"""

from .store import InputSnapshot, archive_run, read_run_evidence

__all__ = ["InputSnapshot", "archive_run", "read_run_evidence"]
