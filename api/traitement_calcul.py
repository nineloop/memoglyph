"""Calcul d'un dépôt, partagé entre le suivi de jobs et le processus de la file."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path
from typing import Callable

from core import attente_quota, docid, erreurs, library, pipeline, semantic, voiceprint
from core.compte_rendu.erreurs import ContexteDepasse
from core.points_reprise import PointsReprise, ecrire_atomiquement
from core.stt_mistral import MistralSTTError

from . import auth, envois, services_compte
from .file_attente import Depot, OptionsTranscription


def _identite_reunion(meta: dict) -> dict:
    return {cle: meta[cle] for cle in ("meeting_id", "project_id") if isinstance(meta.get(cle), str) and meta[cle]}


_MARQUEUR_REPLI_MISTRAL = "repli-mistral"
_REFUS_MISTRAL_402 = "Transcription refusée par Mistral (HTTP 402) : "


def repli_mistral_enregistre(dossier: Path) -> bool:
    return (dossier / _MARQUEUR_REPLI_MISTRAL).is_file()


def options_pipeline(depot: Depot, destination: Path, cle: str | None, publier: Callable[[dict], None],
                     *, repli_mistral: bool = False) -> dict:
    options = depot.options
    assert isinstance(options, OptionsTranscription)
    moteur = "whisper" if repli_mistral else options.moteur
    if options.moteur_implicite and moteur == "mistral":
        # Un dépôt initialement local ne devient jamais un envoi pendant l'attente.
        choix = auth.services_du_compte(depot.compte_id)["transcription"]
        moteur = services_compte.moteur_transcription(
            choix, options.sensibilite, services_compte.proprietaire_du_dossier(destination),
        )
    return {
        "engine_name": moteur, "language": options.langue, "langue_secours": options.langue_secours,
        "mistral_api_key": cle, "llm_provider": options.fournisseur, "diarize_on": options.diariser,
        "profile_on": options.profiler, "timestamps": options.horodatages,
        "sensitivity": options.sensibilite, "capture": options.capture, "output_dir": destination,
        "on_partial": lambda texte: publier({"type": "partial", "text": texte}),
    }


def transcrire(depot: Depot, source: Path, destination: Path, cle: str | None,
              progression: Callable, publier: Callable[[dict], None], reprise: PointsReprise | None = None) -> dict:
    assert isinstance(depot.options, OptionsTranscription)
    repli = reprise is not None and repli_mistral_enregistre(reprise.dossier)
    options = options_pipeline(depot, destination, cle, publier, repli_mistral=repli)
    with attente_quota.suivre(progression) as suivre:
        options.update(progress=suivre, reprise=reprise)
        try:
            sortie, contenu = pipeline.run(source, **options)
        except MistralSTTError as exc:
            if (not depot.options.moteur_implicite or options["engine_name"] != "mistral"
                    or not str(exc).startswith(_REFUS_MISTRAL_402)):
                raise
            if reprise is not None:
                # Le processus qui va lancer Whisper enregistre d'abord la décision.
                # La relance ne dépend ainsi d'aucun événement reçu par le superviseur.
                ecrire_atomiquement(reprise.dossier / _MARQUEUR_REPLI_MISTRAL, b"whisper\n")
            options["engine_name"] = "whisper"
            sortie, contenu = pipeline.run(source, **options)
            repli = True
    resultat = resultat_transcription(depot, sortie, contenu, publier)
    if repli:
        resultat["repli_mistral"] = True
    return resultat


def resultat_transcription(depot: Depot, sortie: Path, contenu: str, publier: Callable[[dict], None]) -> dict:
    library.sync_file(sortie)

    avertissements: list[str] = []

    def avertir(texte: str) -> None:
        avertissements.append(texte)
        publier({"type": "warning", "text": texte})

    for etiquette, indexer in (("recherche par le sens", semantic.index_name), ("registre des voix", voiceprint.index_name)):
        try:
            indexer(sortie.name)
        except Exception as exc:  # noqa: BLE001 — le Markdown reste intact
            avertir(f"{etiquette} indisponible : {exc}")
    meta, _ = library._split_frontmatter(sortie.read_text(encoding="utf-8"))
    resultat = {"name": sortie.name, "content": contenu, **_identite_reunion(meta)}
    erreur = meta.get("diarization_error")
    if isinstance(erreur, str) and erreur.strip():
        avertir(f"diarisation indisponible, locuteurs non identifiés : {erreur}")
    if avertissements:
        resultat["warnings"] = avertissements
    identifiant = meta.get("id")
    if depot.empreinte_source and docid.est_valide(identifiant) and not meta.get("interrupted"):
        try:
            envois.enregistrer(depot.compte_id, identifiant, depot.empreinte_source)
        except sqlite3.Error:
            logging.getLogger(__name__).warning("Enregistrement du doublon terminé indisponible")
    return resultat


def generer_compte_rendu(nom: str, fournisseur: str, cle: str | None, progression: Callable,
                         reprise: PointsReprise | None = None, *,
                         transcript: Path | None, document_id: str | None) -> dict:
    from core import report

    try:
        sortie = report.generate_report(nom, provider=fournisseur, mistral_api_key=cle, progress=progression,
                                        **({"reprise": reprise} if reprise else {}))
    except Exception as exc:  # noqa: BLE001 — conserver la cause, puis rendre l'erreur au traitement
        if transcript is not None:
            try:
                meta, _ = library._strict_frontmatter(transcript.read_text(encoding="utf-8"))
                if (meta.get("id") or None) == document_id:
                    detail = str(exc)
                    if cle:
                        detail = detail.replace(cle, "[masqué]")
                    # Ce nouveau refus se traduit au moment de rouvrir le compte rendu ou Info.
                    cause = (erreurs.code_de(exc)[0] if isinstance(exc, ContexteDepasse)
                             else " ".join(detail.split())[:300] or type(exc).__name__)
                    library.ecrire_champ_meta(transcript, "report_error", cause)
            except (OSError, ValueError):
                logging.getLogger(__name__).warning("Cause de l’échec du compte rendu indisponible")
        raise
    resultat = {"name": sortie["name"], "genre": sortie.get("genre")}
    if sortie.get("warnings"):
        resultat["warnings"] = sortie["warnings"]
    fichier = library.transcript_path(sortie["name"])
    if fichier:
        meta, _ = library._split_frontmatter(fichier.read_text(encoding="utf-8"))
        resultat.update(_identite_reunion(meta))
    return resultat
