"""Render the in-app exercises as a readable Markdown workbook from a single lesson list."""

from __future__ import annotations

import argparse
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter

from . import HERE, LAB

GUIDE = LAB / "docs/meridian-course.md"


class Lesson(BaseModel):
    """Each exercise must open an existing workspace and have one unambiguous answer."""

    model_config = ConfigDict(extra="forbid", strict=True, str_min_length=1, populate_by_name=True)
    title: str
    page: Literal[
        "legacy",
        "warehouse",
        "pipelines",
        "products",
        "metrics",
        "knowledge",
        "virtual",
        "agent",
        "operations",
        "compare",
        "failures",
        "desk",
    ]
    concept: str
    exercise: str = Field(alias="try")
    question: str
    choices: list[str] = Field(min_length=3, max_length=3)
    correct: int = Field(ge=0, le=2)
    reason: str


def lessons() -> list[Lesson]:
    """Use identical validated content at the web and Markdown boundaries."""
    return TypeAdapter(list[Lesson]).validate_python(yaml.safe_load((HERE / "lessons.yaml").read_text()))


def render() -> str:
    """Include answers behind disclosure controls so a learner can predict before revealing."""
    out = [
        "# Meridian field guide",
        "[Start the lab](../README.md#start-with-meridian) · [Runbook](../meridian/README.md) · [Migration guide](migration.md)",
        "Work through one lesson at a time or use the index to revisit a concept. The exercises use synthetic data. Predict the outcome before opening the answer. A running local server is required only for the interactive links.",
        "This workbook and the in-app guide share [one source](../meridian/lessons.yaml). Regenerate it with `.venv/bin/python -m meridian.course --write`.",
    ]
    items = lessons()
    out.append("\n".join(f"{i}. [{lesson.title}](#lesson-{i})" for i, lesson in enumerate(items, 1)))
    for i, lesson in enumerate(items, 1):
        choices = "\n".join(f"- **{letter}** · {choice}" for letter, choice in zip("ABC", lesson.choices))
        out.extend(
            [
                f'<a id="lesson-{i}"></a>\n\n## {i}. {lesson.title}',
                lesson.concept,
                f"**[Open the exercise](http://127.0.0.1:8765/#meridian/{lesson.page})**\n\n{lesson.exercise}",
                "**" + lesson.question + "**",
                choices,
                f"<details>\n<summary>Check your answer</summary>\n\n**{'ABC'[lesson.correct]}** · {lesson.reason}\n\n</details>",
            ]
        )
    out.extend(
        [
            "## Final rehearsal",
            "Start with a reset learner and no solution visible. Explain why two reports match in the first week. Prove why L5 is $115. Reconstruct the member event split, show a physical column and a graph binding, then demonstrate one failed control, one partial cutover and one rollback. Show the decision log to a second learner.",
            "A successful review names the authoritative system, business owner, unit, grain, time policy and evidence for each claim. It also identifies the remaining unknowns. Do not claim that an event caused a purchase from these data.",
        ]
    )
    return "\n\n".join(out) + "\n"


def main() -> None:
    """Fail the staged validation when documentation disagrees with the UI."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write", action="store_true")
    if parser.parse_args().write:
        GUIDE.write_text(render())
    elif not GUIDE.exists() or GUIDE.read_text() != render():
        raise SystemExit("Regenerate docs/meridian-course.md with python -m meridian.course --write")


if __name__ == "__main__":
    main()
