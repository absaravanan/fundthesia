"""Workspace-owned audience definitions and reusable presentation defaults.

Audience identifiers are data. Presentation names select supported renderers;
multiple audiences can share one renderer with independent filters and sections.
"""
from services.workspaces.runtime import resolved_settings

SECTIONS = {
    "generic": {
        "en": ["Findings", "Implications", "Actions", "Coverage gaps"],
        "de": ["Erkenntnisse", "Auswirkungen", "Maßnahmen", "Abdeckungslücken"],
    },
    "investment": {
        "en": ["Top call", "What changed", "Coming up", "Ideas", "Coverage gaps", "What we got wrong"],
        "de": ["Top-Thema", "Was sich geändert hat", "Ausblick", "Ideen", "Abdeckungslücken", "Wo wir falsch lagen"],
    },
    "technical": {
        "en": ["What shipped", "Adopt / trial / ignore", "Price-performance", "Techniques", "Coverage gaps"],
        "de": ["Was veröffentlicht wurde", "Übernehmen / testen / ignorieren", "Preis-Leistung", "Techniken", "Abdeckungslücken"],
    },
}


def definition(db, audience: str) -> dict:
    from services.workspaces import WorkspaceError
    settings = resolved_settings(db, allow_archived=True)
    for item in settings["audiences"]:
        if item["id"] == audience:
            return item
    raise WorkspaceError("unknown configured workspace audience")


def sections(audience: dict, language: str = "en") -> list[str]:
    language = language if language in ("en", "de") else "en"
    return audience.get("digest_sections", {}).get(language) or SECTIONS[audience.get("presentation", "generic")][language]


def reader_takes(audiences: list[dict], output: dict) -> dict:
    """Map verified reader primitives to configured lenses without inventing new model text."""
    result = {}
    for audience in audiences:
        if audience["presentation"] == "investment":
            take = {"what_it_means": output.get("investment_take")}
        elif audience["presentation"] == "technical":
            take = {"adopt": output.get("adopt"), "how_to_try": output.get("how_to_try")}
        else:
            take = {}
        result[audience["id"]] = take
    return result
