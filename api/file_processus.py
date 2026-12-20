"""Exécute le traitement dans un groupe que la garde de progression peut arrêter."""

from __future__ import annotations

import json
import os
import selectors
import signal
import subprocess
import sys
import threading
import time
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel, Field

from core.points_reprise import Reference

from .file_attente import Traitement


INACTIVITE_MAX_S = 15 * 60
DELAI_ARRET_S = 3.0


class EvenementProcessus(BaseModel):
    type: Literal["progress", "partial", "warning", "checkpoint", "done", "error"]
    progress: float | None = None
    code: str | None = None
    params: dict = Field(default_factory=dict)
    message: str = ""
    text: str = ""
    point: Reference | None = None


@dataclass(frozen=True)
class IssueProcessus:
    etat: Literal["termine", "echec", "bloque", "a_reprendre"]
    raison: str = ""
    code: str | None = None
    params: dict | None = None


def _arreter(processus: subprocess.Popen) -> None:
    """Arrête uniquement le groupe créé pour ce traitement, y compris ses sous-commandes."""
    with suppress(ProcessLookupError):
        os.killpg(processus.pid, signal.SIGTERM)
    with suppress(subprocess.TimeoutExpired):
        processus.wait(timeout=DELAI_ARRET_S)
    # Même si Python a répondu au SIGTERM, son inférence ou ffmpeg peuvent encore tourner.
    with suppress(ProcessLookupError):
        os.killpg(processus.pid, signal.SIGKILL)
    processus.wait()
    # wait() ne récolte que le leader. Un descendant en train de s'arrêter peut
    # encore tenir le modèle ou le port, même après la fin du processus Python.
    while True:
        try:
            os.killpg(processus.pid, 0)
        except ProcessLookupError:
            break
        time.sleep(0.02)


def _attendre(lecture: int, processus: subprocess.Popen, publier: Callable[[EvenementProcessus], bool],
             arret: threading.Event, horloge: Callable[[], float]) -> IssueProcessus:
    dernier = horloge()
    tampon = b""
    issue = IssueProcessus("a_reprendre", "Le processus de traitement s’est arrêté.")
    with selectors.DefaultSelector() as selecteur:
        selecteur.register(lecture, selectors.EVENT_READ)
        while not arret.is_set():
            reste = INACTIVITE_MAX_S - (horloge() - dernier)
            if reste <= 0:
                return IssueProcessus("bloque", "L’étape n’a plus progressé pendant 15 min.", "job.progress.timeout")
            if not selecteur.select(timeout=min(0.25, reste)):
                continue
            donnees = os.read(lecture, 65536)
            if not donnees:
                # Un résultat annoncé n'est définitif qu'une fois le processus sorti correctement.
                if issue.etat == "termine" and processus.wait(timeout=DELAI_ARRET_S) != 0:
                    return IssueProcessus("a_reprendre", "Le processus s’est arrêté avant de confirmer le résultat.")
                return issue
            lignes = (tampon + donnees).split(b"\n")
            *completes, tampon = lignes
            for ligne in completes:
                evenement = EvenementProcessus.model_validate_json(ligne)
                if evenement.type == "done":
                    issue = IssueProcessus("termine")
                elif evenement.type == "error":
                    issue = IssueProcessus("echec", evenement.message, evenement.code, evenement.params)
                elif publier(evenement):
                    dernier = horloge()
    return IssueProcessus("a_reprendre", "Le serveur s’est arrêté pendant le traitement.")


def executer(base: Path, traitement: Traitement, cle: str | None, verrou: int,
             publier: Callable[[EvenementProcessus], bool], arret: threading.Event,
             *, horloge: Callable[[], float] = time.monotonic) -> IssueProcessus:
    lecture, ecriture = os.pipe()
    try:
        try:
            processus = subprocess.Popen(  # noqa: S603 — point d’entrée fixe du travailleur
                [sys.executable, "-m", "api.traitement_enfant", str(base), traitement.depot.id,
                 traitement.depot.compte_id, str(ecriture)],
                start_new_session=True, close_fds=True, pass_fds=(ecriture, verrou), stdin=subprocess.PIPE,
            )
        finally:
            os.close(ecriture)
        try:
            # Garder le canal ouvert pendant le traitement. Son EOF permet à l'enfant de détecter la mort de l'API.
            assert processus.stdin is not None
            processus.stdin.write(json.dumps({"cle": cle}).encode() + b"\n")
            processus.stdin.flush()
            return _attendre(lecture, processus, publier, arret, horloge)
        finally:
            _arreter(processus)
            if processus.stdin is not None:
                with suppress(BrokenPipeError):
                    processus.stdin.close()
    finally:
        os.close(lecture)
