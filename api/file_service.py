"""Travailleur unique et suivi SSE de la file durable."""

from __future__ import annotations

import fcntl
import logging
import os
import sqlite3
import threading
import time
from collections import OrderedDict
from contextlib import contextmanager, suppress
from datetime import datetime
from pathlib import Path
from typing import Callable

from core import config, etapes, messages, resources
from core.points_reprise import ResultatTraitement

from . import file_processus, traitement_calcul
from .file_attente import Depot, FileAttente, OptionsCompteRendu, OptionsRelanceVoix, OptionsTranscription, Traitement
from .jobs import JobEvent


_ETAT_COMPATIBLE = {
    "en_attente": "pending", "en_cours": "running", "termine": "done", "echec": "error",
    "attend_decision": "pending", "bloque": "error", "annule": "error", "a_reprendre": "error",
}
_JOURNAL = logging.getLogger(__name__)


class FileService:
    def __init__(self, base: FileAttente, releve: Callable[[], None], verrou_arret: Path,
                 *, migrer: Callable[[], None] | None = None) -> None:
        self.base = base
        self.ecrire_releve = releve
        self._verrou_arret = verrou_arret
        self._stop = threading.Event()
        self._reveil = threading.Event()
        self._verrou = threading.Lock()
        self._cles: dict[str, str] = {}
        self._evenements: OrderedDict[str, list[JobEvent]] = OrderedDict()
        self._sequence = time.time_ns() // 1_000_000
        self._verrou_processus = os.open(base.base.with_suffix(".service.lock"), os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(self._verrou_processus, fcntl.LOCK_EX | fcntl.LOCK_NB)
            if migrer is not None:
                migrer()
            self.base.constater_interruption()
        except BaseException:
            os.close(self._verrou_processus)
            raise
        self._fil = threading.Thread(target=self._boucle, name="file-traitements", daemon=True)

    def demarrer(self) -> None:
        self.ecrire_releve()
        self._reveil.set()
        self._fil.start()

    def arreter(self) -> None:
        self._stop.set()
        self._reveil.set()
        self._fil.join(timeout=15)
        if self._fil.is_alive():
            raise RuntimeError("Le travailleur de la file ne s’est pas arrêté.")
        with self._verrou:
            self._cles.clear()
        os.close(self._verrou_processus)

    def _retenir_cle(self, identifiant: str, cle: str | None) -> None:
        if cle:
            with self._verrou:
                self._cles[identifiant] = cle

    def deposer(self, depot: Depot, cle: str | None) -> Traitement:
        self._retenir_cle(depot.id, cle)
        try:
            resultat = self.base.deposer(depot)
        except BaseException:
            with self._verrou:
                self._cles.pop(depot.id, None)
            raise
        self.changement()
        return resultat

    def relancer(self, traitement: Traitement, cle: str | None) -> bool:
        with self._verrou:
            reprise = self.base.relancer(traitement)
            if reprise and cle:
                self._cles[traitement.depot.id] = cle
        if reprise:
            self.changement()
        return reprise

    def _cle_necessaire(self, traitement: Traitement) -> bool:
        depot = traitement.depot
        if not depot.cle_fournie:
            return False
        options = depot.options
        # Un repli enregistré rend la clé inutile pour la transcription locale seule.
        return not (isinstance(options, OptionsTranscription) and not options.profiler
                    and traitement_calcul.repli_mistral_enregistre(self.base.racine / depot.id))

    def cle_de_relance_requise(self, traitement: Traitement) -> bool:
        return traitement.etat in ("a_reprendre", "annule", "bloque", "echec") and self._cle_necessaire(traitement)

    def _transition_sans_cle(self, traitement: Traitement, transition: Callable[[], bool]) -> bool:
        # La relance ne doit pas pouvoir enregistrer sa nouvelle clé entre
        # la transition réussie et le retrait de celle du dépôt précédent.
        with self._verrou:
            if not transition():
                return False
            self._cles.pop(traitement.depot.id, None)
            return True

    def annuler(self, traitement: Traitement) -> bool:
        return self._transition_sans_cle(traitement, lambda: self.base.annuler(traitement))

    def abandonner(self, traitement: Traitement) -> bool:
        return self._transition_sans_cle(traitement, lambda: self.base.abandonner(traitement))

    def retirer_annule(self, traitement: Traitement, nettoyer: Callable[[], None]) -> bool:
        return self._transition_sans_cle(traitement, lambda: self.base.retirer_annule(traitement, nettoyer))

    def changement(self) -> None:
        self.ecrire_releve()
        self._reveil.set()

    @contextmanager
    def _prise_sans_arret(self):
        descripteur = os.open(self._verrou_arret, os.O_CREAT | os.O_RDWR, 0o600)
        try:
            fcntl.flock(descripteur, fcntl.LOCK_EX | fcntl.LOCK_NB)
            yield
        finally:
            os.close(descripteur)

    def _boucle(self) -> None:
        while not self._stop.is_set():
            self._reveil.wait()
            self._reveil.clear()
            while not self._stop.is_set():
                try:
                    if not self.base.a_traiter():
                        break
                    with resources.heavy(label="file de traitements", exclusif=True):
                        with self._prise_sans_arret():
                            traitement = self.base.prendre()
                            if traitement is not None:
                                self.ecrire_releve()
                        if traitement is not None:
                            self._traiter(traitement)
                except (resources.ResourcesBusy, BlockingIOError):
                    self._stop.wait(0.25)
                except sqlite3.Error:
                    _JOURNAL.warning("Le travailleur attend que la file SQLite soit accessible", exc_info=True)
                    self._stop.wait(1)
                    # Ici le processus est terminé. Une panne de la base pendant sa sortie
                    # ne doit pas laisser une prise orpheline bloquer les prochains dépôts.
                    with suppress(sqlite3.Error):
                        self.base.constater_interruption()
                        self.ecrire_releve()

    def _traiter(self, traitement: Traitement) -> None:
        identifiant = traitement.depot.id
        suivi = traitement.suivi.model_copy(deep=True)
        derniere_fraction = -1.0

        def publier(evenement: file_processus.EvenementProcessus) -> bool:
            nonlocal derniere_fraction
            avance = False
            if evenement.type == "progress" and evenement.progress is not None:
                etape = etapes.groupe_etape(evenement.code)
                avance = evenement.progress > derniere_fraction
                derniere_fraction = max(derniere_fraction, evenement.progress)
                suivi.progression = max(suivi.progression, evenement.progress)
                suivi.message, suivi.message_code, suivi.message_params = evenement.message, evenement.code, evenement.params
                if etape in traitement.depot.plan:
                    suivi.etape = etape
                self._pousser(identifiant, {
                    "type": "progress", "progress": suivi.progression, "message": suivi.message,
                    "code": suivi.message_code, "params": suivi.message_params,
                })
            elif evenement.type == "checkpoint" and evenement.point is not None:
                point = evenement.point
                avance = point.etape not in suivi.points
                suivi.points[point.etape] = point
                finie = "compte_rendu" if point.etape == "rapport_prepare" else point.etape
                if finie != "resultat" and finie not in suivi.finies:
                    suivi.finies.append(finie)
            else:
                avance = evenement.type == "partial" and bool(evenement.text.strip())
                self._pousser(identifiant, {"type": evenement.type, "text": evenement.text})
            self.base.actualiser(traitement, suivi, avance=avance)
            return avance

        try:
            with self._verrou:
                cle = self._cles.pop(identifiant, None)
            if self._stop.is_set():
                issue = file_processus.IssueProcessus("a_reprendre", "Le serveur s’est arrêté avant le calcul.")
            elif not cle and self._cle_necessaire(traitement):
                issue = file_processus.IssueProcessus(
                    "a_reprendre", "La clé de cette requête doit être fournie à nouveau.", "job.credentials.required",
                )
            else:
                issue = file_processus.executer(self.base.base, traitement, cle, self._verrou_processus, publier, self._stop)
            resultat = self.resultat(traitement) if issue.etat == "termine" else None
            if issue.etat == "termine" and resultat is None:
                issue = file_processus.IssueProcessus("a_reprendre", "Le résultat du traitement est indisponible.")
        except Exception as exc:  # noqa: BLE001 — un incident du superviseur ne termine pas le travailleur
            # Une exception de décodage peut contenir le message brut de l’enfant.
            _JOURNAL.warning("Le traitement de la file a été interrompu (%s)", type(exc).__name__)
            issue = file_processus.IssueProcessus("a_reprendre", "Le traitement a été interrompu.")
            resultat = None

        suivi.erreur = issue.raison or None
        suivi.erreur_code = issue.code
        suivi.erreur_params = issue.params or {}
        if resultat is not None:
            suivi.progression = 1.0
            suivi.repli_mistral = resultat.get("repli_mistral") is True
            suivi.reunion = {cle: resultat[cle] for cle in ("name", "meeting_id", "project_id") if cle in resultat}
        self.base.achever(traitement, issue.etat, suivi)
        self.ecrire_releve()

    def _pousser(self, identifiant: str, evenement: dict) -> None:
        with self._verrou:
            self._sequence += 1
            flux = self._evenements.setdefault(identifiant, [])
            flux.append(JobEvent(self._sequence, evenement))
            self._evenements.move_to_end(identifiant)
            while len(self._evenements) > config.MAX_JOB_HISTORY_TOTAL:
                self._evenements.popitem(last=False)

    def evenements_apres(self, traitement: Traitement, depuis: int) -> list[JobEvent]:
        with self._verrou:
            return [e for e in self._evenements.get(traitement.depot.id, ()) if e.id > depuis]

    def resultat(self, traitement: Traitement) -> dict | None:
        fichier = self.base.racine / traitement.depot.id / "resultat.json"
        try:
            return ResultatTraitement.model_validate_json(fichier.read_bytes()).resultat
        except FileNotFoundError:
            return None

    def titulaire(self) -> Traitement | None:
        return self.base.cours()

    @staticmethod
    def statut(traitement: Traitement) -> str:
        return _ETAT_COMPATIBLE[traitement.etat]

    def releve(self) -> list[dict]:
        titulaire = self.titulaire()
        if titulaire is None:
            return []
        return [{"id": titulaire.depot.id, "nature": titulaire.depot.nature_exposee, "statut": "running", "durable": True,
                 "progression": titulaire.suivi.progression,
                 "depuis": datetime.fromtimestamp(titulaire.commence or titulaire.depose).strftime("%H:%M")}]

    def vue(self, traitement: Traitement) -> dict:
        depot, suivi = traitement.depot, traitement.suivi
        en_attente = traitement.etat == "en_attente"
        prochain = self.titulaire() if en_attente else None
        if prochain is not None and prochain.depot.compte_id != depot.compte_id:
            prochain = None
        categorie = None
        if prochain is not None:
            categorie = {"compte_rendu": "rapport", "relance_voix": "voix"}.get(
                prochain.depot.options.nature, "transcription",
            )
        return {
            "id": depot.id, "nature": depot.nature_exposee, "statut": _ETAT_COMPATIBLE[traitement.etat],
            "etat_file": traitement.etat, "en_attente": en_attente, "en_attente_de": categorie,
            "position": 1 + self.base.devant(traitement) if en_attente else None,
            "titulaire_depuis": prochain.commence if prochain else None,
            "titulaire_titre": prochain.depot.titre if prochain else None,
            "progression": suivi.progression, "titre": depot.titre, "projet_id": depot.projet_id,
            "projet_nom": depot.projet_nom, "etape": depot.plan.index(suivi.etape) + 1 if suivi.etape in depot.plan else None,
            "etapes": len(depot.plan), "etape_arret": suivi.etape, "etapes_faites": suivi.finies,
            "message_code": suivi.message_code, "message_params": suivi.message_params, "debut": traitement.depose,
            "meeting": suivi.reunion, "repli_mistral": suivi.repli_mistral, "erreur": suivi.erreur, "erreur_code": suivi.erreur_code,
            "erreur_params": suivi.erreur_params, "cle_requise": self.cle_de_relance_requise(traitement),
            "reunion_existante": depot.reunion_existante.model_dump()
            if traitement.etat == "attend_decision" and depot.reunion_existante else None,
            **({"document_id": depot.options.document_id}
               if isinstance(depot.options, (OptionsCompteRendu, OptionsRelanceVoix)) and depot.options.document_id else {}),
        }

    def snapshot(self, traitement: Traitement) -> dict:
        vue = self.vue(traitement)
        message = traitement.suivi.message
        if traitement.etat == "annule":
            annulation = messages.traitement_annule()
            message, vue["erreur_code"] = str(annulation), annulation.code
        elif traitement.etat == "a_reprendre" and not vue["erreur_code"]:
            message = "Le traitement a été interrompu. Retrouvez-le dans « À reprendre »."
            vue["erreur_code"] = "job.restart.required"
        return {**vue, "status": vue["statut"], "progress": vue["progression"], "message": message,
                "error": vue["erreur"] or (message if vue["statut"] == "error" else None),
                "error_code": vue["erreur_code"], "error_params": vue["erreur_params"],
                "result": self.resultat(traitement) if traitement.etat == "termine" else None}
