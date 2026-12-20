"""Rendu déterministe du Markdown, des liens vers la transcription et de l'index de recherche."""
from __future__ import annotations

from .transcription import sec

JETON_DEFAUT = "[{h}]"           # Horodatage en texte simple.
JETON_APPLICATION = "[source {h}]"  # format des horodatages cliquables dans l'interface
A_VERIFIER = ("déplacée", "douteuse", "absente")


def en_markdown(cr: dict, g, meta: dict, verifs: list, modele: str, jeton: str = JETON_DEFAUT) -> str:
    douteuses = {(v["rubrique"], v["horodatage"], v["texte"]) for v in verifs if v["verdict"] in A_VERIFIER}
    titre = meta.get("title", "Réunion")
    duree = meta.get("duration", "?")
    if isinstance(duree, int):  # YAML 1.1 lit 01:43:27 comme un nombre de secondes (6207)
        duree = f"{duree // 3600:02d}:{duree % 3600 // 60:02d}:{duree % 60:02d}"
    out = [f"# Compte rendu : {titre}", "",
           f"_{meta.get('date', '')} · durée {duree} · modèle {modele} · gabarit {g.id} v{g.version}_", ""]
    if g.resume:
        out += ["## Résumé", "", cr["resume"], ""]
    for r in g.rubriques:
        out += [f"## {r.titre}", ""]
        elems = cr.get(r.id, [])
        if not elems:
            out += ["_Aucun._", ""]
            continue
        for el in elems:
            corps = f"**{el['qui']}** : {el['quoi']}" if "qui" in el else el.get("texte") or el.get("quoi", "")
            if (el.get("reponse") or "").strip():
                corps += f" — _Réponse_ : {el['reponse']}"
            alerte = " ⚠ _heure à vérifier_" if (r.id, el["horodatage"], el.get("texte") or el.get("quoi")) in douteuses else ""
            if el.get("heure_origine"):
                alerte += f" _(heure réparée ; écrite {el['heure_origine']})_"
            out.append(f"- {corps} {jeton.format(h=el['horodatage'])}{alerte}")
        out.append("")
    return "\n".join(out)


def en_index(cr: dict, g, meta: dict, verifs: list, modele: str) -> list:
    """Une entrée par élément : c'est ce que l'index de recherche consomme (texte, rubrique, instant)."""
    verdict = {(v["rubrique"], v["horodatage"], v["texte"]): v["verdict"] for v in verifs}
    lignes = []
    if g.resume:
        lignes.append({"document_id": meta.get("id"), "rubrique": "resume", "texte": cr["resume"],
                       "horodatage": None, "secondes": None, "modele": modele})
    for r in g.rubriques:
        for el in cr.get(r.id, []):
            t = el.get("texte") or el.get("quoi")
            lignes.append({"document_id": meta.get("id"), "date": str(meta.get("date", "")), "rubrique": r.id,
                           "texte": t, "qui": el.get("qui"), "horodatage": el["horodatage"],
                           "secondes": sec(el["horodatage"]), "citation": verdict.get((r.id, el["horodatage"], t)),
                           "modele": modele, **({"reponse": el["reponse"]} if "reponse" in el else {}),
                           **({"heure_origine": el["heure_origine"]} if el.get("heure_origine") else {})})
    return lignes
