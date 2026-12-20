"""Références synthétiques des tests du compte rendu."""

GENRES_A_ENGAGEMENTS = {"projet", "steerco"}


def reponse_structuree(schema: dict | None) -> dict | None:
    """Reconnaît la demande du compte rendu typé parmi les appels simulés."""
    proprietes = (schema or {}).get("properties", {})
    if not any("horodatage" in champ.get("items", {}).get("properties", {}) for champ in proprietes.values()):
        return None
    return {nom: [] if champ["type"] == "array" else "La réunion a permis de faire le point."
            for nom, champ in proprietes.items()}
