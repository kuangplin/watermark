"""A per-learner migration rehearsal. Approvals move report routes, never warehouse data."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing
from datetime import datetime, timezone
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .build import Record
from .reports import TEAMS, legacy, reconcile, stable_id
from .runtime import Store

Role = Literal["analyst", "engineer", "finance", "steward", "operator", "executive", "auditor"]
CONSUMERS = TEAMS[:3]


class Routing(BaseModel):
    """Only reviewed steps can update this local routing state."""

    model_config = ConfigDict(extra="forbid", validate_assignment=True)
    phase: int = Field(default=0, ge=0, le=7)
    approved: str = ""
    moved: list[str] = Field(default_factory=list)
    policy: Literal["v1", "v2"] = "v1"
    change: Literal["none", "proposed", "reviewed"] = "none"


# The step descriptions also drive the UI. Every command is independently checked on the server.
STEPS: dict[str, tuple[Role, str, str]] = {
    "discover": (
        "analyst",
        "Inventory reports",
        "Identify each consumer and the formula behind its current total.",
    ),
    "adopt": (
        "engineer",
        "Check publications",
        "Confirm the product receipts, source fingerprint and physical grain.",
    ),
    "shadow": (
        "analyst",
        "Run in parallel",
        "Keep all old consumers live and compare both weeks with Finance.",
    ),
    "approve": (
        "finance",
        "Approve the differences",
        "Accept documented corrections to each legacy report against the journal.",
    ),
    "certify": (
        "steward",
        "Certify the definition",
        "Review grain, ownership and the sale-date refund policy.",
    ),
    "switch": ("operator", "Move a consumer", "Route one weekly dashboard to the approved definition."),
    "deprecate": ("steward", "Deprecate old views", "Confirm every dependent dashboard has moved."),
    "retire": (
        "operator",
        "Retire old views",
        "Mark legacy reporting retired. Keep the physical views available for recovery.",
    ),
    "recheck": (
        "analyst",
        "Restart parallel review",
        "Invalidate previous approvals and compare the updated reports again.",
    ),
    "rollback": (
        "operator",
        "Restore legacy routes",
        "Send all consumers back to their original views and require fresh approvals.",
    ),
    "propose": (
        "finance",
        "Propose posting date",
        "Assess which weeks and downstream reports would change.",
    ),
    "review": (
        "steward",
        "Review policy impact",
        "Accept the weekly deltas and the narrower list of valid breakdowns.",
    ),
    "activate": (
        "operator",
        "Activate v2",
        "Apply the posting-date policy to the migrated weekly reports.",
    ),
    "revert": ("operator", "Restore v1", "Switch the migrated reports back to original sale dates."),
}
PHASES = (
    "Legacy",
    "Inventoried",
    "Adopted",
    "Parallel run",
    "Finance approved",
    "Certified",
    "Deprecated",
    "Retired",
)


def allowed(state: Routing) -> list[str]:
    """Allow partial cutover. A legacy dependency prevents retirement."""
    first = ("discover", "adopt", "shadow", "approve", "certify")
    if state.phase < len(first):
        return [first[state.phase]]
    if len(state.moved) < len(CONSUMERS):
        return ["switch"] + (["rollback"] if state.moved else [])
    actions = ["rollback"]
    if state.change == "none":
        if state.phase == 5:
            actions.insert(0, "deprecate")
        elif state.phase == 6:
            actions.insert(0, "retire")
        actions.append("propose" if state.policy == "v1" else "revert")
    else:
        actions.insert(0, "review" if state.change == "proposed" else "activate")
    return actions


def advance(state: Routing, role: Role, command: str, team: str, evidence: Record) -> Routing:
    """Enforce role, dependency and evidence gates independently of button visibility."""
    if command == "reset":
        return Routing()
    if (
        command == "recheck"
        and state.approved
        and not state.moved
        and state.approved != evidence["id"]
        and role == "analyst"
    ):
        return Routing(phase=2)
    if command not in allowed(state):
        raise ValueError("Complete the preceding review and move all remaining dependencies first")
    if role != STEPS[command][0]:
        raise ValueError(f"Only {STEPS[command][0]} can perform this step")
    if command == "rollback":
        return Routing(phase=2)
    if command not in ("discover", "adopt") and not evidence["passed"]:
        raise ValueError("Control failed. Resolve the source or journal mismatch before promotion")
    if state.approved and state.approved != evidence["id"]:
        raise ValueError("Evidence changed. Start a fresh parallel run before approval")
    updated = state.model_copy(deep=True)
    if command == "switch":
        if team not in CONSUMERS or team in state.moved:
            raise ValueError("Choose an active legacy consumer")
        updated.moved.append(team)
    elif command == "propose":
        updated.change = "proposed"
    elif command == "review":
        updated.change = "reviewed"
    elif command in ("activate", "revert"):
        updated.policy = "v2" if command == "activate" else "v1"
        updated.change = "none"
    else:
        updated.phase += 1
        if command == "shadow":
            updated.approved = evidence["id"]
    return updated


def desk(
    store: Store,
    learner: str,
    role: Role = "analyst",
    command: str = "",
    team: str = "",
    expected: int = -1,
) -> Record:
    """Serialize competing decisions and link each decision to its prior state and evidence."""
    evidence = reconcile(store)
    with closing(sqlite3.connect(store.root / "progress.sqlite", timeout=5)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS decisions (
            learner TEXT, seq INTEGER, payload TEXT, digest TEXT, PRIMARY KEY(learner,seq))""")
        db.execute("BEGIN IMMEDIATE" if command else "BEGIN")
        state = Routing()
        previous = ""
        events: list[Record] = []
        for seq, body, digest in db.execute(
            "SELECT seq,payload,digest FROM decisions WHERE learner=? ORDER BY seq", [learner]
        ):
            event = json.loads(body)
            if (
                seq != len(events) + 1
                or event["previous"] != previous
                or stable_id([learner, seq, event]) != digest
            ):
                raise ValueError("Migration history changed. Check the local audit file")
            state = Routing.model_validate(event["state"])
            previous = digest
            events.append(dict(seq=seq, digest=digest, **event))
        if command:
            if expected != len(events):
                raise ValueError("Another tab changed this decision. Reload the desk")
            state = advance(state, role, command, team, evidence)
            event = dict(
                previous=previous,
                role=role,
                action=command,
                team=team if command == "switch" else "",
                at=datetime.now(timezone.utc).isoformat(),
                evidence=evidence["id"],
                state=state.model_dump(),
            )
            seq = len(events) + 1
            digest = stable_id([learner, seq, event])
            db.execute(
                "INSERT INTO decisions VALUES (?,?,?,?)", [learner, seq, json.dumps(event), digest]
            )
            events.append(dict(seq=seq, digest=digest, **event))
        db.commit()
    weeks = [legacy(store, period)["reports"] for period in ("W1", "W2")]
    values = [row[1] for row in evidence["sale" if state.policy == "v1" else "posting"]]
    healthy = evidence["passed"] and state.approved in ("", evidence["id"])
    consumers = []
    for name in CONSUMERS:
        prior = [report[name]["value"] for report in weeks]
        live = name in state.moved
        consumers.append(
            dict(
                name=name,
                legacy=prior,
                target=values,
                route=state.policy if live else "legacy",
                current=(values if healthy else None) if live else prior,
            )
        )
    phase = "Partial cutover" if state.phase == 5 and state.moved else PHASES[state.phase]
    if state.phase == 5 and len(state.moved) == len(CONSUMERS):
        phase = "Cut over"
    actions_now = allowed(state)
    if state.approved and state.approved != evidence["id"]:
        actions_now = ["rollback" if state.moved else "recheck"]
    actions = [dict(id=k, role=STEPS[k][0], label=STEPS[k][1], detail=STEPS[k][2]) for k in actions_now]
    return dict(
        state=state.model_dump(),
        phase=phase,
        seq=len(events),
        consumers=consumers,
        events=events[-30:][::-1],
        actions=actions,
        healthy=healthy,
        evidence=evidence,
    )


def packet(report: Record, revision: str) -> str:
    """Export the actual learner decisions and differences for a human review, without hidden rows."""
    proof = report["evidence"]
    lines = [
        "# Meridian migration review",
        "",
        "Synthetic rehearsal. The role choices below are local simulations. They do not establish real approval.",
        "",
        f"**{report['phase']}** · Policy {report['state']['policy']} · Decision {report['seq']}",
        "",
        f"Evidence is {'current' if report['healthy'] else 'on hold'}. The reporting window is Nov 23 through Dec 6, 2026.",
        "",
        "## Weekly routes",
        "",
        "| Consumer | Route | Old W1 | Old W2 | Current W1 | Current W2 |",
        "|---|---|---:|---:|---:|---:|",
    ]
    for consumer in report["consumers"]:
        values = consumer["legacy"] + (consumer["current"] or [None, None])
        cells = [
            consumer["name"].title(),
            consumer["route"],
            *["Held" if v is None else f"${v:,.2f}" for v in values],
        ]
        lines.append("| " + " | ".join(cells) + " |")
    lines.extend(["", "## Checks", ""])
    for item in proof["controls"]:
        lines.append(f"- [{'x' if item['passed'] else ' '}] {item['name']} · {item['detail']}")
    lines.extend(["", "## Policy comparison", ""])
    for sale, posting in zip(proof["sale"], proof["posting"]):
        lines.append(
            f"- {sale[0]} · Sale date ${sale[1]:,.2f} · Posting date ${posting[1]:,.2f} · Change ${posting[1] - sale[1]:+,.2f}"
        )
    lines.extend(["", "## Recent decisions", ""])
    for item in reversed(report["events"]):
        lines.append(
            f"- {item['seq']} · {item['at']} · {item['role']} · {item['action']} {item['team']} · `{item['digest']}`"
        )
    if not report["events"]:
        lines.append("No decisions recorded.")
    lines.extend(["", "## Next review", ""])
    for action in report["actions"]:
        lines.append(f"- {action['role'].title()} · {action['label']}. {action['detail']}")
    lines.extend(
        [
            "",
            "## Evidence",
            "",
            f"- Package `{revision}`",
            f"- Control report `{proof['id']}`",
            f"- View definitions `{proof['viewHash']}`",
            "",
            "The log shows up to 30 recent decisions. The worksheet in the migration guide covers the independent review needed before changing a real report.",
        ]
    )
    return "\n".join(lines) + "\n"
