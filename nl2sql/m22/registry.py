"""The delivery registry: the one source of truth for the datasets the user received.

A delivery is one approved execution, identified by its run id (the approval digest only authorizes: two approvals of the same plan and SQL share one). The register
(`ws.deliveries`, persisted, in the order the executions happened) says what was delivered; this class also holds what can still be brought back (the newest `keep`
deliveries' artifacts, memory only) and the sandbox image each one answers follow-up questions from.

Nothing else may hold rows that can be put back on screen. Direct restoration, going back through the plan history, rebuilding, the follow-up sandbox, the guidance of
a delivery and the export all resolve a delivery here, so availability, identity and retention are decided in one place: a delivery that was evicted is gone for every
entry point, and a restoration never changes the order the executions happened in."""
from __future__ import annotations

import time

from . import wording as P

from .workspace import Workspace, _core


class DeliveryRegistry:
    def __init__(self, ws: Workspace):
        self.ws = ws
        self.kept: dict[str, dict] = {}        # delivery id -> {"sql", "dataset", "validation", "guidance"}: what restoring brings back (the newest `keep`)
        self.images: dict[str, object] = {}    # run id -> sandbox image of that delivery's rows (follow-up questions); dropped with the delivery

    # ------------------------------------------------------------------ identity and chronology
    @property
    def deliveries(self) -> list[dict]:
        """In the order the executions happened. Restoring a delivery never reorders it."""
        return self.ws.deliveries

    def get(self, delivery_id: str) -> dict | None:
        return next((d for d in self.deliveries if d["id"] == delivery_id), None)

    def current(self) -> dict | None:
        """The delivery whose run produced the dataset on screen (None before the first one, or for an extraction that was never delivered)."""
        ds = self.ws.get("dataset")
        return next((d for d in self.deliveries if d["run_id"] == ds.get("run_id")), None) if ds else None

    def for_plan(self, plan: dict) -> list[dict]:
        """The deliveries made for this plan, newest execution first."""
        core = _core(plan)
        return [d for d in reversed(self.deliveries) if d["plan_core"] == core]

    # ------------------------------------------------------------------ registering and retaining
    def register(self, art: dict, data: dict, validation: dict, keep: int) -> dict:
        """Only a checked result is a delivery: one that passed every material check, or an intentional bounded preview (explicitly incomplete, isolated from the validated ones)."""
        if not validation["ok"] and not data.get("preview"):
            raise ValueError("a result that failed material validation is never registered as a delivery")
        ws, plan = self.ws, art["plan"]
        d = {"id": f"D{len(ws.deliveries) + 1}", "title": P.title(plan), "plan": plan, "plan_core": _core(plan), "approval": data["approval"], "run_id": data["run_id"],
             "schema_fingerprint": data["schema_fingerprint"], "n_rows": data["n_rows"], "columns": list(data["columns"]), "complete": bool(data.get("complete", not data["truncated"])),
             "checks_ok": bool(validation["ok"]), "preview": bool(data.get("preview")), "version": ws.version, "at": round(time.time(), 1), "sql": data["sql"]}
        ws.deliveries.append(d)
        self.kept[d["id"]] = {"sql": art, "dataset": data, "validation": validation, "guidance": None}
        for old in [x["id"] for x in ws.deliveries][:-keep]:
            self.evict(old)
        return d

    def evict(self, delivery_id: str) -> None:
        gone = self.kept.pop(delivery_id, None)
        if gone and gone.get("dataset"):
            self.images.pop(gone["dataset"].get("run_id"), None)

    def retained(self, d: dict) -> bool:
        return d["id"] in self.kept

    def artifacts(self, d: dict) -> dict | None:
        """What this delivery brings back, or None when it is not retained or what is retained is not that delivery. The only way to read restorable rows."""
        kept = self.kept.get(d["id"])
        if kept is None or not kept.get("dataset") or kept.get("sql") is None or kept.get("validation") is None:
            return None
        ds = kept["dataset"]
        if ds.get("run_id") != d["run_id"] or ds["approval"] != d["approval"] or ds["n_rows"] != d["n_rows"] or len(ds["rows"]) != d["n_rows"] \
                or bool(ds.get("complete", not ds.get("truncated"))) != d["complete"] or (not ds.get("rows") and d["n_rows"]):
            return None
        return kept

    def remember_guidance(self, delivery: dict | None, guidance) -> None:
        if delivery and delivery["id"] in self.kept:
            self.kept[delivery["id"]]["guidance"] = guidance

    # ------------------------------------------------------------------ the follow-up sandbox
    def image(self, ds: dict, build):
        """The sandbox image of a dataset's rows, built once per delivery (by run id). An image never outlives its delivery."""
        if ds["run_id"] not in self.images:
            self.images[ds["run_id"]] = build(ds["columns"], ds["rows"])
        return self.images[ds["run_id"]]

    def prune(self) -> None:
        """Drop the images of datasets that are neither retained nor on screen."""
        live = {k["dataset"].get("run_id") for k in self.kept.values() if k.get("dataset")} | {(self.ws.get("dataset") or {}).get("run_id")}
        for run_id in [r for r in self.images if r not in live]:
            del self.images[run_id]
