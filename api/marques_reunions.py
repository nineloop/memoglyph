"""Marques de liste, à partir des documents déjà sélectionnés par la portée."""

from __future__ import annotations

import json
import re
from contextlib import closing
from pathlib import Path

from core import library, sensitivity
from core.docid import est_valide

from . import portee, relance_voix
from .file_attente import Traitement

_AVIS_GENERES = "<!-- memoglyph:generated-notices -->"
_COMPTE_CITATIONS = re.compile(r"- (?:Citations à vérifier|Citations to check)\s*:\s*([0-9]+)\.")


def _compter_citations(corps: str) -> int | None:
    # Le moteur écrit son propre total dans le bloc d'avis, en FR ou EN. Les
    # réserves agrégées de l'index incluent d'autres causes. Un ancien rapport
    # sans ce total ne donne pas de nombre fiable.
    lignes = corps.splitlines()
    marques = [i for i, ligne in enumerate(lignes) if ligne.strip() == _AVIS_GENERES]
    if len(marques) != 1:
        return None
    comptes = [m[1] for ligne in lignes[marques[0] + 1:]
               if (m := _COMPTE_CITATIONS.fullmatch(ligne.strip()))]
    if len(comptes) != 1:
        return None
    try:
        return int(comptes[0]) or None
    except ValueError:
        return None


def _cle(document: dict) -> tuple:
    return (document["name"], document.get("id"), document.get("project_id"), document.get("meeting_id"))


def _comptes_citations(rapports: list[dict]) -> dict[tuple, int | None]:
    if not rapports:
        return {}
    # L'index contient déjà le corps. Une seule requête, bornée aux rapports
    # autorisés, permet de garder une seule ouverture Markdown par réunion.
    requete = """
        SELECT d.name, d.id, d.project_id, d.meeting_id, d.body
        FROM json_each(?) AS attendu
        JOIN transcripts AS d ON d.name = json_extract(attendu.value, '$[0]')
            AND d.id IS json_extract(attendu.value, '$[1]')
            AND d.project_id IS json_extract(attendu.value, '$[2]')
            AND d.meeting_id IS json_extract(attendu.value, '$[3]')
        WHERE d.type = 'report'
    """
    cles = json.dumps([_cle(rapport) for rapport in rapports])
    with closing(library._conn()) as conn:
        return {_cle(ligne): _compter_citations(ligne["body"] or "")
                for ligne in map(dict, conn.execute(requete, (cles,)))}


def _chemins() -> dict[tuple[str | None, str], Path]:
    # Une seule énumération. Les entrées sans projet gardent la priorité
    # historique à la racine, les autres résolvent le nom dans leur projet.
    projets = {dossier: projet.id for dossier, projet in portee._manifestes()}
    chemins: dict[tuple[str | None, str], Path] = {}
    for chemin in library._iter_md():
        if projet := projets.get(chemin.parent):
            chemins[projet, chemin.name] = chemin
        if chemin.parent == library.OUTPUT_DIR:
            chemins[None, chemin.name] = chemin
        else:
            chemins.setdefault((None, chemin.name), chemin)
    return chemins


def _lire_entete(chemin: Path) -> dict:
    try:
        with chemin.open(encoding="utf-8-sig") as fichier:
            ouverture = fichier.readline()
            if ouverture.rstrip("\n") != "---":
                return {}
            lignes = [ouverture]
            for ligne in fichier:
                lignes.append(ligne)
                if ligne.rstrip("\n") == "---":
                    meta, _ = library._strict_frontmatter("".join(lignes))
                    return meta
    except (OSError, ValueError):
        pass
    return {}


def _meme_document(meta: dict, attendu: dict) -> bool:
    return all(meta.get(cle) == attendu.get(cle) for cle in ("id", "meeting_id", "project_id"))


def etat_capture(traitement: Traitement, projets: dict[str, Path],
                 redactions: set[tuple[str | None, str]]) -> dict:
    """Les seuls états d'un dépôt du jeton, à partir de la réunion dans sa portée actuelle."""
    if traitement.etat in ("en_attente", "attend_decision"):
        return {"transcription": "en_attente"}
    if traitement.etat == "en_cours":
        plan = traitement.depot.plan
        etape = traitement.suivi.etape
        return {"transcription": "transcription", "etape": plan.index(etape) + 1 if etape in plan else None,
                "etapes": len(plan)}
    if traitement.etat != "termine":
        return {"transcription": "a_relancer"}

    indisponible = {"transcription": "indisponible"}
    meeting_id = (traitement.suivi.reunion or {}).get("meeting_id")
    if not est_valide(meeting_id):
        return indisponible
    projets_concernes = projets.keys() & set(library.projets_de_la_reunion(meeting_id))
    if len(projets_concernes) != 1:
        return indisponible
    projet_id, = projets_concernes
    reunion = library.get_meeting(meeting_id, project_id=projet_id)
    if not reunion:
        return indisponible

    # Même après un déplacement, la provenance du dépôt doit encore exister dans cette réunion.
    # Les marqueurs se lisent dans les en-têtes seuls, sans charger les citations des rapports.
    entetes = []
    for document in reunion["transcripts"]:
        nom = document["name"]
        chemin = projets[projet_id] / nom
        if Path(nom).name != nom or chemin.is_symlink() or not est_valide(document.get("id")):
            continue
        meta = _lire_entete(chemin)
        capture = meta.get("capture")
        if (_meme_document(meta, document) and isinstance(capture, dict)
                and capture.get("capture_id") == traitement.depot.capture_id):
            entetes.append(meta)
    if len(entetes) != 1 or entetes[0].get("interrupted"):
        return indisponible

    meta, = entetes
    document_id = meta["id"]
    cause = meta.get("report_error")
    if (projet_id, document_id) in redactions:
        compte_rendu = "redaction"
    elif isinstance(cause, str) and cause.strip():
        compte_rendu = "a_refaire"
    else:
        rapport_present = any(rapport.get("source_document_id") == document_id for rapport in reunion["reports"])
        compte_rendu = "pret" if rapport_present else "a_faire"
    titre = reunion.get("title")
    return {"transcription": "pret", "voix": "pretes" if meta.get("diarization") else "a_refaire",
            "compte_rendu": compte_rendu, "meeting_id": meeting_id, "project_id": projet_id,
            **({"titre_reunion": titre} if isinstance(titre, str) and titre.strip() else {})}


def _lire_document(reunion: dict, document: dict,
                   chemins: dict[tuple[str | None, str], Path]) -> tuple[dict, relance_voix.Document | None]:
    chemin = chemins.get((document.get("project_id"), document["name"]))
    if chemin is None or chemin.is_symlink():
        return {}, None
    if reunion.get("preferred_transcript") and not reunion.get("diarization"):
        try:
            doc = relance_voix.lire(chemin)
        except relance_voix.RelanceVoixRefusee:
            return {}, None
        return (doc.meta, doc) if _meme_document(doc.meta, document) else ({}, None)
    meta = _lire_entete(chemin)
    return (meta if _meme_document(meta, document) else {}), None


def enrichir(reunions: list[dict], *, ecriture: bool) -> list[dict]:
    if not reunions:
        return []
    chemins = _chemins()
    # La vue de la réunion ouvre son premier compte rendu, le plus récent.
    documents = [(r, (r.get("reports") or [None])[0]) for r in reunions]
    comptes = _comptes_citations([rapport for _, rapport in documents if rapport is not None])
    resultat = []
    for reunion, rapport in documents:
        transcript = reunion.get("preferred_transcript")
        document = transcript or rapport
        meta, voix = _lire_document(reunion, document, chemins) if document is not None else ({}, None)
        effective = library.sensibilite_effective(
            meta.get("sensitivity", reunion.get("sensitivity")), reunion["id"], reunion.get("project_id"))
        # Si la sensibilité a changé après la sélection de la portée partagée,
        # les marques suivent la règle de lecture de la réunion.
        if not ecriture and effective == sensitivity.ULTRA_CONFIDENTIEL:
            continue
        cause = meta.get("report_error") if transcript else None
        resultat.append({
            **reunion,
            **relance_voix.etat_document(voix, ecriture=ecriture),
            "sensitivity_effective": effective,
            "report_error": (cause.strip() or None) if isinstance(cause, str) else None,
            "citations_a_verifier": comptes.get(_cle(rapport)) if rapport is not None else None,
        })
    return resultat
