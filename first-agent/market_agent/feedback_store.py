import json
from pathlib import Path


def _read_json(path: Path, default):
    if not path.exists():
        return default
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return default


class FeedbackStore:
    def __init__(self, feedback_path: str, last_generation_path: str) -> None:
        self.feedback_path = Path(feedback_path)
        self.last_generation_path = Path(last_generation_path)

    def _ensure_parent(self, path: Path) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)

    def _write_json(self, path: Path, payload: object) -> str | None:
        self._ensure_parent(path)
        try:
            path.write_text(
                json.dumps(payload, indent=2, ensure_ascii=True),
                encoding="utf-8",
            )
        except OSError as error:
            detail = error.strerror or str(error)
            return f"Could not persist local agent memory to {path.name}: {detail}"
        return None

    def get_feedback(self) -> dict:
        feedback = _read_json(
            self.feedback_path,
            {
                "families": {},
                "history": [],
            },
        )
        if "families" not in feedback:
            feedback = {
                "families": feedback.get("engines", {}),
                "history": feedback.get("history", []),
            }
        return feedback

    def get_last_run(self) -> dict | None:
        return _read_json(self.last_generation_path, None)

    def get_last_generation(self) -> dict | None:
        return self.get_last_run()

    def record_run(self, payload: dict) -> str | None:
        return self._write_json(self.last_generation_path, payload)

    def record_generation(self, payload: dict) -> str | None:
        return self.record_run(payload)

    def record_feedback(self, outcome: str, workflow_name: str | None = None) -> dict:
        feedback = self.get_feedback()
        last_run = self.get_last_run()

        target = (
            last_run
            if last_run
            and (
                workflow_name is None
                or last_run.get("workflow_name") == workflow_name
                or last_run.get("game_name") == workflow_name
            )
            else None
        )
        if target is None and last_run is None:
            raise ValueError("No previous workflow found to review.")
        if target is None:
            raise ValueError(f"No stored workflow found for {workflow_name}.")

        family = target.get("family") or target.get("engine_name") or "operations"
        family_stats = feedback["families"].setdefault(family, {"approved": 0, "rejected": 0})
        if outcome == "approved":
            family_stats["approved"] += 1
        else:
            family_stats["rejected"] += 1

        feedback["history"].append(
            {
                "workflow_name": target.get("workflow_name") or target.get("game_name"),
                "goal": target.get("goal") or target.get("idea"),
                "family": family,
                "outcome": outcome,
                "summary": target.get("summary"),
                "source": target.get("source"),
            }
        )
        feedback["history"] = feedback["history"][-50:]

        warning = self._write_json(self.feedback_path, feedback)
        if warning:
            raise RuntimeError(warning)
        return target
