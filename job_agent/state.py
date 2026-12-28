"""Merkt sich bereits gesehene Stellen (refnr), damit geplante Läufe nur
neue Treffer hervorheben. Bewusst eine flache JSON-Datei im Repo — der
wöchentliche GitHub-Actions-Lauf committet sie zusammen mit dem Report."""

import json
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_STATE_PATH = Path("docs/job-search/.seen_jobs.json")


class SeenJobs:
    def __init__(self, path: str | Path | None = None) -> None:
        self.path = Path(path) if path else DEFAULT_STATE_PATH
        self._jobs: dict[str, dict[str, Any]] = {}

    @classmethod
    def load(cls, path: str | Path | None = None) -> "SeenJobs":
        state = cls(path)
        if state.path.exists():
            with open(state.path, encoding="utf-8") as fh:
                try:
                    jobs = json.load(fh)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"Invalid job state JSON in {state.path}") from exc
            if not isinstance(jobs, dict):
                raise ValueError(f"Job state in {state.path} must be a JSON object")
            state._jobs = jobs
        return state

    def is_new(self, refnr: str) -> bool:
        return refnr not in self._jobs

    def mark_seen(self, refnr: str, title: str = "", employer: str = "") -> None:
        if not isinstance(refnr, str) or not refnr:
            raise ValueError("Job reference number must be a non-empty string")
        if refnr not in self._jobs:
            self._jobs[refnr] = {
                "first_seen": date.today().isoformat(),
                "title": title,
                "employer": employer,
            }

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "w", encoding="utf-8") as fh:
            json.dump(self._jobs, fh, ensure_ascii=False, indent=2, sort_keys=True)
            fh.write("\n")

    def __len__(self) -> int:
        return len(self._jobs)
