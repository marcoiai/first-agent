from datetime import datetime, UTC


def get_current_time() -> str:
    return datetime.now(UTC).isoformat()


def brainstorm_next_steps(goal: str, family: str | None = None) -> list[str]:
    normalized = goal.strip()
    if family == "price-research":
        return [
            f"Collect comparable prices and market positions for: {normalized}",
            "Remove weak comparables and define the realistic floor, target band, and premium ceiling",
            "Choose the price position only after checking the margin at each band",
        ]
    if family == "pricing":
        return [
            f"Quantify the price, margin, and competitor context for: {normalized}",
            "Choose one controlled pricing move and define the rollback rule",
            "Track conversion and margin together for the first 24 to 72 hours",
        ]
    if family == "catalog":
        return [
            f"Audit the title, attributes, and trust signals for: {normalized}",
            "List the top buyer doubts the page should answer earlier",
            "Refresh copy and media in the order most likely to improve conversion",
        ]
    if family == "support":
        return [
            f"Collect the repeated buyer questions behind: {normalized}",
            "Turn the best answer into both a reply macro and listing improvement",
            "Track whether question volume falls after copy changes",
        ]
    if family == "growth":
        return [
            f"Identify the highest-leverage growth experiment for: {normalized}",
            "Define the margin guardrail before launching the experiment",
            "Review the result quickly and keep only what improves economics",
        ]
    return [
        f"Clarify the commercial outcome you want from: {normalized}",
        f"Break '{normalized}' into smaller store-operation steps",
        "Choose the first operational action that can be executed today",
    ]
