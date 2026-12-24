"""Grading rules (DOMAIN_RULES §10): marks to percentage, letter, points and GPA.

The rules are the ``grading_rules`` system setting; the defaults are a common 4.0 scale. A sheet
keeps a copy of the rules it was published with. All arithmetic is exact (``Decimal``).
"""
from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable, NamedTuple, Optional

from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import select

from app.models import SystemSetting

SETTING_KEY = "grading_rules"
CENT = Decimal("0.01")


class GradeStep(BaseModel):
    model_config = ConfigDict(extra="forbid")
    letter: str = Field(min_length=1, max_length=4, pattern=r"^\S+$")
    min_percentage: Decimal = Field(ge=0, le=100, decimal_places=2)
    points: Decimal = Field(ge=0, le=10, decimal_places=2)


class GradingRules(BaseModel):
    model_config = ConfigDict(extra="forbid")
    internal_max: int = Field(40, ge=1, le=1000)
    final_max: int = Field(60, ge=1, le=1000)
    #: Below this share of either part the subject is failed, whatever the total.
    part_pass_percentage: Decimal = Field(Decimal(40), ge=0, le=100, decimal_places=2)
    #: Best grade first; the last one starts at 0, earns 0 points and is the failing grade.
    scale: list[GradeStep] = Field(min_length=2, max_length=15, default_factory=lambda: [
        GradeStep(letter=letter, min_percentage=Decimal(low), points=Decimal(points))
        for letter, low, points in (("A", "90", "4.0"), ("A-", "80", "3.7"), ("B+", "70", "3.3"),
                                    ("B", "60", "3.0"), ("B-", "50", "2.7"), ("F", "0", "0"))])

    @model_validator(mode="after")
    def _check_scale(self) -> "GradingRules":
        if len({s.letter for s in self.scale}) != len(self.scale):
            raise ValueError("Each grade needs its own letter")
        for better, worse in zip(self.scale, self.scale[1:]):
            if better.min_percentage <= worse.min_percentage or better.points <= worse.points:
                raise ValueError(f"{better.letter} must need a higher percentage and earn more points than {worse.letter}")
        if self.scale[-1].min_percentage != 0 or self.scale[-1].points != 0:
            raise ValueError("The last grade is the failing one: it must start at 0% and earn 0 points")
        return self

    def to_json(self) -> dict:
        data = self.model_dump()
        return {**data, "part_pass_percentage": float(self.part_pass_percentage),
                "scale": [{"letter": s.letter, "min_percentage": float(s.min_percentage), "points": float(s.points)}
                          for s in self.scale]}


class Grade(NamedTuple):
    percentage: Decimal  # rounded for display; the letter is decided on the exact value
    letter: str
    points: Decimal
    passed: bool


def rounded(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def grade(rules: GradingRules, internal: Optional[Decimal], final: Optional[Decimal], final_absent: bool) -> Optional[Grade]:
    """The grade, or None while marks are missing. Missing the final exam is a fail."""
    if internal is None or (final is None and not final_absent):
        return None
    exact = (internal + (final or 0)) * 100 / Decimal(rules.internal_max + rules.final_max)
    failing = rules.scale[-1]
    step = next(s for s in rules.scale if exact >= s.min_percentage)
    parts = ((internal, rules.internal_max), (final or Decimal(0), rules.final_max))
    if final_absent or any(got * 100 < rules.part_pass_percentage * most for got, most in parts):
        step = failing
    return Grade(rounded(exact), step.letter, step.points, step is not failing)


def gpa(subjects: Iterable[tuple[Decimal, int]]) -> Optional[Decimal]:
    """Average of the points weighted by credits; failed subjects count as 0. None without credits."""
    rows = list(subjects)
    credits = sum(c for _, c in rows)
    return rounded(sum((p * c for p, c in rows), Decimal(0)) / credits) if credits else None


async def get_rules(db) -> GradingRules:
    value = (await db.execute(select(SystemSetting.value).where(SystemSetting.key == SETTING_KEY))).scalar()
    return GradingRules.model_validate(value) if value else GradingRules()


async def save_rules(db, rules: GradingRules, *, actor_id: int) -> None:
    """The caller commits. Published sheets keep the rules they were published with."""
    row = (await db.execute(select(SystemSetting).where(SystemSetting.key == SETTING_KEY).with_for_update())).scalars().first()
    if row is None:
        row = SystemSetting(key=SETTING_KEY, category="academic", data_type="json", is_active=True,
                            description="Marks per part, pass marks and grade scale")
        db.add(row)
    row.value = rules.to_json()
    row.updated_by = actor_id
