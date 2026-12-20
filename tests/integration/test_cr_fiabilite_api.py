"""Fiabilité du compte-rendu par l'API (audit externe, A1) : refus avant tout travail.

Un CR cite `[source HH:MM:SS]` ; sans horodatage il n'aurait rien à citer. La
combinaison est refusée en 400 à la transcription comme à la génération, avant
la réservation de la machine et avant tout appel au modèle.
"""
from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api import main as api_main
from api.jobs import JobManager
from core import compte_rendu, docid, library, projects, report
from tests.conftest import COMPTE_DE_TEST
from tests.integration.test_regeneration_job import attendre, resultat_compte_rendu

pytestmark = pytest.mark.integration


@pytest.fixture
def client(monkeypatch, tmp_path, isolated_stores):
    monkeypatch.setattr(api_main, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(api_main, "jobs", JobManager())
    sortie = isolated_stores["output_dir"]
    projects.ensure_inbox(sortie)
    _dossier, inbox = projects.personal_inbox(sortie, COMPTE_DE_TEST)
    return TestClient(api_main.app), _dossier, inbox


def _ecrire(dossier, nom, project_id, corps) -> None:
    (dossier / nom).write_text(
        f"---\nid: {docid.nouveau()}\nmeeting_id: {docid.nouveau()}\nproject_id: {project_id}\n"
        f"title: {nom}\n---\n\n## Transcript\n\n{corps}\n", encoding="utf-8")


def test_transcrire_sans_horodatage_ni_cr_reste_permis(client, monkeypatch) -> None:
    http, _dossier, _inbox = client

    def arret(*a, **k):
        raise RuntimeError("arrêt du test après l'acceptation")

    monkeypatch.setattr(api_main.pipeline, "run", arret)

    reponse = http.post("/api/transcribe", files={"file": ("a.wav", b"a")},
                        data={"report_on": "false", "timestamps": "false"})

    assert reponse.status_code == 200


def test_generer_un_cr_sur_un_transcript_sans_horodatage_est_refuse(client, monkeypatch) -> None:
    http, dossier, inbox = client
    _ecrire(dossier, "sans-heure.md", inbox.id, "Bonjour à tous. On fixe le prix.")
    library.reindex()
    appels = []
    monkeypatch.setattr(report, "generate_report", lambda *a, **k: appels.append(a))

    # Le refus d’un fichier sans horodatage doit précéder le lancement du traitement.
    # La route par traitements reprend le contrôle de l’ancienne route synchrone.
    reponse = http.post("/api/transcript/sans-heure.md/report/jobs", params={"view_scope": "all"})

    assert reponse.status_code == 400 and "horodatage" in reponse.json()["detail"]
    assert appels == []
    assert http.get("/api/jobs").json()["traitements"] == []


def test_generer_un_cr_sur_un_transcript_non_diarise_horodate_est_permis(client, monkeypatch) -> None:
    http, dossier, inbox = client
    _ecrire(dossier, "horodate.md", inbox.id, "[00:00:01] Bonjour à tous.\n\n[00:00:04] On fixe le prix.")
    library.reindex()
    monkeypatch.setattr(report, "generate_report", lambda name, **k: {"name": "cr.md", "content": "CR"})

    # Vérifier le compte rendu du transcript horodaté à la fin du traitement.
    # La réponse au dépôt porte désormais un identifiant de traitement et non le résultat.
    reponse = http.post("/api/transcript/horodate.md/report/jobs", params={"view_scope": "all"})

    assert resultat_compte_rendu(http, reponse)["name"] == "cr.md"


# Le suivi HTTP doit conserver la cause précise d’un refus du moteur.
# Une erreur actuelle de quota vérifie ce contrat après le retrait d’ExtractionVide et de la réponse 422.
def test_un_quota_atteint_conserve_sa_cause_dans_le_traitement(client, monkeypatch) -> None:
    http, dossier, inbox = client
    _ecrire(dossier, "note.md", inbox.id, "[00:00:01] Bonjour.\n\n[00:00:04] Au revoir.")
    library.reindex()

    def quota(*a, **k):
        raise compte_rendu.QuotaAtteint("Quota du modèle atteint.")

    monkeypatch.setattr(report, "generate_report", quota)
    reponse = http.post("/api/transcript/note.md/report/jobs", params={"view_scope": "all"})

    assert reponse.status_code == 200, reponse.text
    etat = attendre(http, reponse.json()["job_id"])
    assert etat["status"] == "error"
    assert etat["error_code"] == "step.error.rateLimited"
    assert etat["error"] == "Quota du modèle atteint."
