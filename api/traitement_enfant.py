"""Point d'entrée interne du traitement surveillé par l'API."""

from __future__ import annotations

import json
import os
import signal
import sys
import threading
from pathlib import Path
from typing import Callable

from core import config, erreurs, library, messages
from core.points_reprise import PointsReprise, ResultatTraitement

from . import auth, portee, relance_voix, traitement_calcul
from .file_attente import FileAttente, OptionsRelanceVoix, OptionsTranscription, Traitement, source_transcription


def _sans_cle(valeur: object, cle: str) -> object:
    if isinstance(valeur, str):
        return valeur.replace(cle, "[masqué]")
    if isinstance(valeur, dict):
        return {_sans_cle(champ, cle): _sans_cle(contenu, cle) for champ, contenu in valeur.items()}
    if isinstance(valeur, (list, tuple)):
        return [_sans_cle(item, cle) for item in valeur]
    return valeur


def _surveiller_parent() -> None:
    # Le superviseur garde le canal ouvert du lancement à la fin. Si l'API meurt,
    # les moteurs et leurs sous-commandes doivent partir avant un autre travailleur.
    # Une lecture brute ne tient pas le verrou de sys.stdin quand Python se termine.
    if not os.read(sys.stdin.fileno(), 1):
        os.killpg(os.getpgrp(), signal.SIGKILL)


def executer(file: FileAttente, traitement: Traitement, cle: str | None, publier: Callable[[dict], None]) -> None:
    depot = traitement.depot
    compte = auth.utilisateur_actif_par_id(depot.compte_id)
    if compte is None or depot.projet_id is None:
        raise ValueError("Le compte ou le projet de destination est indisponible.")
    destination, _projet = portee.projet(compte, depot.projet_id)
    dossier = file.racine / depot.id
    if dossier.is_symlink() or dossier.resolve().parent != file.racine.resolve():
        raise ValueError("Le dossier du traitement est invalide.")
    reprise = PointsReprise(dossier, lambda point: publier({"type": "checkpoint", "point": point.model_dump()}),
                            traitement.suivi.points)
    resultat = reprise.lire("resultat", ResultatTraitement)
    if resultat is not None:
        return

    def progres(fraction: float, message: str) -> None:
        publier({"type": "progress", "progress": fraction, **messages.evenement_message(message)})

    options = depot.options
    if isinstance(options, OptionsTranscription):
        source = source_transcription(dossier, options.fichier)
        if source is None:
            raise ValueError("Le fichier du traitement est indisponible.")
        sortie = traitement_calcul.transcrire(depot, source, destination, cle, progres, publier, reprise)
    elif isinstance(options, OptionsRelanceVoix):
        sortie = relance_voix.executer(destination, options, reprise, progres)
    else:
        document = library.transcript_path(options.nom_transcript)
        if document is None or document.parent != destination:
            raise ValueError("Le transcript de la réunion est indisponible.")
        meta, _ = library._split_frontmatter(document.read_text(encoding="utf-8"))
        if options.document_id and meta.get("id") != options.document_id:
            raise ValueError("Le transcript a changé depuis le dépôt du compte rendu.")
        sortie = traitement_calcul.generer_compte_rendu(
            options.nom_transcript, options.fournisseur, cle, progres, reprise,
            transcript=document, document_id=options.document_id or None,
        )
    reprise.ecrire("resultat", ResultatTraitement(resultat=sortie))


def main() -> None:
    base, identifiant, compte_id, descripteur = sys.argv[1:]
    if os.getpgrp() != os.getpid():
        raise RuntimeError("Le processus de traitement exige son propre groupe.")
    cle = json.loads(sys.stdin.readline())["cle"]
    threading.Thread(target=_surveiller_parent, name="file-parent", daemon=True).start()
    with os.fdopen(int(descripteur), "w", encoding="utf-8", buffering=1) as sortie:
        def publier(evenement: dict) -> None:
            if cle:
                for champ in ("message", "text", "params"):
                    if champ in evenement:
                        evenement[champ] = _sans_cle(evenement[champ], cle)
            sortie.write(json.dumps(evenement) + "\n")

        try:
            config.load_env()
            file = FileAttente(Path(base))
            traitement = file.lire(identifiant, compte_id)
            if traitement is None or traitement.etat != "en_cours":
                raise ValueError("Traitement introuvable dans la file active.")
            executer(file, traitement, cle, publier)
        except Exception as exc:  # noqa: BLE001 — une erreur fonctionnelle est une issue du processus
            cause = exc.args[0] if exc.args else None
            code, params = (cause.code, dict(cause.params)) if isinstance(cause, messages.Message) else erreurs.code_de(exc)
            publier({"type": "error", "code": code, "params": params, "message": str(exc)})
        else:
            publier({"type": "done"})


if __name__ == "__main__":
    main()
