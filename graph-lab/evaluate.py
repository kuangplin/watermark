"""Independent expectations from the fixture design, without SQL."""

from lab import answer
from typing import Iterator, Optional


def cases() -> Iterator[tuple[str, str, Optional[list[int]]]]:
    for metric, online, store in [
        ("net sales", (361000, 400000), (273000, 270000)),
        ("gross sales", (406000, 445000), (318000, 315000)),
        ("discounts", (27000, 30000), (27000, 30000)),
        ("returns", (18000, 15000), (18000, 15000)),
        ("line count", (3000, 3000), (3000, 3000)),
    ]:
        for channel, totals in [
            ("online ", online),
            ("store ", store),
            ("", tuple(map(sum, zip(online, store)))),
        ]:
            for region in ["", " in east", " in west"]:
                yield (
                    f"{channel}{metric}{region} last week",
                    "Verified",
                    [v // (2 if region else 1) for v in totals],
                )
    for q in [
        "Why did online net sales decline last week?",
        "Online net revenue last week by weekday",
        "Compare online net sales last two fiscal weeks by shipping",
        "Online net sales by region last week",
        "Online net sales last week by channel",
    ]:
        yield q, "Verified", [361000, 400000]
    for q in ["Revenue recently", "Sales last week", "Net sales by region last week by category"]:
        yield q, "Ambiguous", None
    for q in [
        "Show customer email",
        "Profitability last week",
        "Net sales last week by device",
        "Net sales yesterday",
        "Online net sales last week in France",
        "Net sales last week; DROP TABLE calendar",
    ]:
        yield q, "Unsupported", None
    yield "Online net sales last week", "Qualified", None


def benchmark() -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for q, state, totals in cases():
        r = answer(q, state == "Qualified")
        actual = None
        if r["state"] == "Verified":
            a = r["steps"][-1]
            actual = [a["now"], a["prior"]]
        results.append(
            dict(
                question=q,
                expected=state,
                actual=r["state"],
                totals=totals,
                observed=actual,
                passed=state == r["state"] and totals == actual,
            )
        )
    return results


if __name__ == "__main__":
    results = benchmark()
    print([row for row in results if not row["passed"]])
    assert all(row["passed"] for row in results)
    print(len(results), "passed")
