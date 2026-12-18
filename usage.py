"""Local accounting for model requests (polling never generates more tokens)."""
import json
from datetime import datetime, timezone


def estimate(row, rates):
    total, cached, output = (row[k] for k in ("input_tokens", "cached_input_tokens", "output_tokens"))
    if None in (total, cached, output) or not 0 <= cached <= total:
        return None
    cost = 0
    for count, key in [(total - cached, "input"), (cached, "cached_input"), (output, "output")]:
        price = rates.get(key)
        if count and price is None:
            return None
        if count:
            cost += count * price
    return cost / 1_000_000


class Usage:
    def __init__(self, folder, model, mode, rates):
        self.folder = folder
        self.model = model
        self.mode = mode
        self.rates = rates
        self.rows = []

    def record(self, stage, scene, status, reply=None, *, poll=False):
        row = dict(timestamp=datetime.now(timezone.utc).isoformat(), adventure=self.folder.name,
                   stage=stage, scene_id=scene, context_mode=self.mode, model=self.model, status=status)
        row["request_type"] = "poll" if poll else "generation"
        for key in ("input_tokens", "cached_input_tokens", "output_tokens"):
            row[key] = getattr(reply, key, None)
        row["currency"] = self.rates.get("currency")
        row["estimated_cost"] = estimate(row, self.rates) if row["currency"] else None
        with (self.folder / "usage.jsonl").open("a", encoding="utf-8") as log:
            log.write(json.dumps(row) + "\n")
        if not poll:
            self.rows.append(row)

    def report(self):
        print(f"Run: {len(self.rows)} model request(s)")
        for group, stages in [("Planning", ("plot", "outline", "art_plan", "review_plot")), ("Scene writing", ("scene",)),
                              ("Extraction", ("scene_note", "memory")), ("Mechanics", ("state", "state_review", "items"))]:
            rows = [row for row in self.rows if row["stage"] in stages]
            if not rows:
                continue
            def total(key):
                values = [row[key] for row in rows]
                return sum(values) if None not in values else None

            tokens = [total(key) for key in ("input_tokens", "cached_input_tokens", "output_tokens")]
            counts = "/".join("?" if n is None else str(n) for n in tokens)
            cost = total("estimated_cost")
            price = "unknown" if cost is None else f"{self.rates['currency']} {cost:.6f}"
            print(f"{group}: {len(rows)} request(s), input/cached/output {counts}, estimated cost {price}")
