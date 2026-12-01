"""RunResult: everything about one run, savable for the viewer (spec 8.4)."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import List, Optional, Union

FORMAT = "elevsim-result"
VERSION = 1


@dataclass
class RunResult:
    scenario: dict
    algorithm: str
    end_reason: str
    final_time: int
    passengers: List[dict]
    elevator_stats: List[dict]
    stop_log: List[list]
    frames: Optional[list] = None
    error: Optional[str] = None
    _metrics: Optional[dict] = field(default=None, repr=False)

    @property
    def ok(self) -> bool:
        return self.end_reason == "done"

    def metrics(self, long_wait: int = 60) -> dict:
        from .grader import compute_metrics
        if long_wait == 60 and self._metrics is not None:
            return dict(self._metrics)
        m = compute_metrics(self, long_wait=long_wait)
        if long_wait == 60:
            self._metrics = m
        return dict(m)

    def stop_sequences(self) -> List[list]:
        """Per elevator: ``[time, floor, dir]`` for every door opening."""
        return [list(log) for log in self.stop_log]

    def to_dict(self) -> dict:
        return {
            "format": FORMAT,
            "version": VERSION,
            "scenario": self.scenario,
            "algorithm": self.algorithm,
            "end_reason": self.end_reason,
            "error": self.error,
            "final_time": self.final_time,
            "metrics": {k: (None if isinstance(v, float) and v != v else v) for k, v in self.metrics().items()},
            "passengers": self.passengers,
            "elevator_stats": self.elevator_stats,
            "stop_log": self.stop_log,
            "frames": self.frames,
        }

    def save(self, path: Union[str, Path]) -> Path:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("w", encoding="utf-8") as fh:
            json.dump(self.to_dict(), fh, separators=(",", ":"))
        return path

    @classmethod
    def load(cls, path: Union[str, Path]) -> "RunResult":
        with Path(path).open(encoding="utf-8") as fh:
            data = json.load(fh)
        if data.get("format") != FORMAT:
            raise ValueError(f"{path}: not an elevsim result file")
        return cls(
            scenario=data["scenario"],
            algorithm=data["algorithm"],
            end_reason=data["end_reason"],
            final_time=data["final_time"],
            passengers=data["passengers"],
            elevator_stats=data["elevator_stats"],
            stop_log=data["stop_log"],
            frames=data.get("frames"),
            error=data.get("error"),
        )

    def __repr__(self) -> str:
        return (f"RunResult({self.algorithm} on {self.scenario.get('name')}: {self.end_reason}, "
                f"t={self.final_time}, passengers={len(self.passengers)})")
