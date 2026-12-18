"""The outline records only what exists before the first decision."""
import random
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, model_validator


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, str_strip_whitespace=True)


class Named(Strict):
    id: str
    label: str


class Balance(Named):
    amount: int


class Score(Named):
    initial: int | str
    minimum: int | None
    maximum: int | Literal["initial"] | None

    def dice(self):
        match = re.fullmatch(r"([1-9][0-9]?)d([1-9][0-9]{0,3})([+-][0-9]+)?", self.initial)
        if not match:
            raise ValueError(f"{self.id}: expected a fixed integer or NdS+K dice rule")
        return int(match[1]), int(match[2]), int(match[3] or 0)

    def roll(self):
        if isinstance(self.initial, int):
            return self.initial
        count, sides, bonus = self.dice()
        return sum(random.randint(1, sides) for _ in range(count)) + bonus

    @model_validator(mode="after")
    def limits(self):
        low = high = self.initial
        if isinstance(low, str):
            n, sides, bonus = self.dice()
            low, high = n + bonus, n * sides + bonus
        if ((self.minimum is not None and low < self.minimum)
                or (isinstance(self.maximum, int) and high > self.maximum)):
            raise ValueError(f"{self.id}: starting score outside limits")
        return self


class Opening(Strict):
    situation: str
    stats: list[Score]
    equipment: list[Named]
    quantities: list[Balance]
    notes: list[Named]
    private: list[Named]

    @model_validator(mode="after")
    def unique(self):
        ids, labels = set(), set()
        for item in self.stats + self.equipment + self.quantities + self.notes + self.private:
            if not item.id or not item.label or item.id in ids or item.label.casefold() in labels:
                raise ValueError(f"outline.json opening: duplicate or empty grant/label {item.id}: {item.label}")
            if isinstance(item, Balance) and item.amount < 0:
                raise ValueError(f"outline.json opening: negative balance {item.id}")
            ids.add(item.id)
            labels.add(item.label.casefold())
        return self
