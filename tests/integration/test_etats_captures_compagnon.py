"""Projection des captures à travers l'API, avec jetons et file durable réels."""
from __future__ import annotations

import time
from uuid import uuid4

import pytest
import yaml

from api import main as api_main
from api.file_attente import FileAttente, Suivi
from api.file_service import FileService
from core import docid, library, projects
from tests.integration.test_jetons_appareil import comptes as comptes
from tests.integration.test_jetons_appareil import connecte, creer_jeton, porteur

pytestmark = [pytest.mark.integration, pytest.mark.sans_session]


@pytest.fixture
def file_capture(comptes, tmp_path, monkeypatch):
    base = FileAttente(tmp_path / "capturer.sqlite")
    monkeypatch.setattr(FileService, "_boucle", lambda _service: None)
    service = FileService(base, lambda: None, tmp_path / "arret.lock")
    monkeypatch.setattr(api_main.app.state, "file_service", service, raising=False)
    monkeypatch.setattr(api_main.media, "probe_duration", lambda _fichier: 190)
    service.demarrer()
    try:
        yield base
    finally:
        service.arreter()


def deposer(client, nom):
    capture_id = str(uuid4())
    reponse = client.post("/api/transcribe", files={"file": (f"{nom}.wav", nom.encode())},
                           data={"capture_id": capture_id, "capture_mode": "visio"})
    assert reponse.status_code == 200, reponse.text
    return reponse.json()["job_id"], capture_id


def terminer(file, comptes, depot, *, diarisation=False, meeting_id=None):
    job_id, capture_id = depot
    en_cours = file.prendre()
    assert en_cours is not None and en_cours.depot.id == job_id
    dossier, projet = projects.personal_inbox(comptes, "alice")
    fichier = dossier / f"{job_id}.md"
    meta = {
        "id": docid.nouveau(), "meeting_id": meeting_id or docid.nouveau(), "project_id": projet.id,
        "diarization": diarisation, "capture": {"capture_id": capture_id},
        "title": "Titre propre à la capture",
    }
    fichier.write_text(f"---\n{yaml.safe_dump(meta)}---\n\n[00:00:01] Corps du transcript à garder dans le web.",
                       encoding="utf-8")
    library.reindex()
    file.achever(en_cours, "termine", Suivi(reunion={
        "name": fichier.name, "meeting_id": meta["meeting_id"], "project_id": projet.id,
    }, erreur="Diagnostic brut de transcription"))
    return fichier, meta


def lire(client, job_id):
    reponse = client.get("/api/jobs")
    assert reponse.status_code == 200, reponse.text
    etat = next(t for t in reponse.json()["traitements"] if t["id"] == job_id)["capture"]
    assert etat.pop("depose") > 0
    return etat


def test_le_jeton_retrouve_uniquement_sa_capture_et_sans_contenu(file_capture, comptes):
    alice = connecte("alice")
    jeton, secret = creer_jeton(alice)
    compagnon = porteur(secret)
    _, secret_autre = creer_jeton(alice, "Autre appareil")
    _, secret_bruno = creer_jeton(connecte("bruno"))
    avant_depot = time.time()
    depot = deposer(compagnon, "visio")
    apres_depot = time.time()
    fichier, meta = terminer(file_capture, comptes, depot)
    job_web, _ = deposer(alice, "web")
    library.ecrire_champ_meta(fichier, "report_error", "Diagnostic brut du compte rendu")

    reponse = compagnon.get("/api/jobs")
    assert reponse.status_code == 200
    [ligne] = reponse.json()["traitements"]
    assert ligne["id"] == depot[0]
    assert avant_depot <= ligne["capture"]["depose"] <= apres_depot
    etat = {cle: valeur for cle, valeur in ligne["capture"].items() if cle != "depose"}
    assert etat == {
        "transcription": "pret", "voix": "a_refaire", "compte_rendu": "a_refaire",
        "meeting_id": meta["meeting_id"], "project_id": meta["project_id"],
        "titre_reunion": meta["title"],
    }
    for valeur in ("Corps du transcript", "Diagnostic brut", fichier.name, meta["id"], depot[1], jeton["id"]):
        assert valeur not in reponse.text
    assert "capture" not in compagnon.get(f"/api/jobs/{depot[0]}").json()
    assert porteur(secret_autre).get("/api/jobs").json()["traitements"] == []
    assert porteur(secret_bruno).get("/api/jobs").json()["traitements"] == []
    lignes_web = alice.get("/api/jobs").json()["traitements"]
    assert any(t["id"] == job_web for t in lignes_web)
    assert all("capture" not in t and "depose" not in t for t in lignes_web)
    assert alice.delete(f"/api/jetons/{jeton['id']}").status_code == 200
    assert compagnon.get("/api/jobs").status_code == 401


def test_en_attente_en_cours_et_en_echec(file_capture):
    _, secret = creer_jeton(connecte("alice"))
    compagnon = porteur(secret)
    job_id, _ = deposer(compagnon, "visio")
    assert lire(compagnon, job_id) == {"transcription": "en_attente"}
    traitement = file_capture.prendre()
    assert traitement is not None and traitement.depot.id == job_id
    file_capture.actualiser(traitement, Suivi(etape=traitement.depot.plan[0]), avance=True)
    assert lire(compagnon, job_id) == {
        "transcription": "transcription", "etape": 1, "etapes": len(traitement.depot.plan),
    }
    file_capture.achever(traitement, "echec", Suivi(erreur="Diagnostic brut"))
    assert lire(compagnon, job_id) == {"transcription": "a_relancer"}
    assert "Diagnostic brut" not in compagnon.get("/api/jobs").text


def test_le_compte_rendu_actif_prime_sur_l_echec_et_le_rapport_existant(file_capture, comptes):
    alice = connecte("alice")
    _, secret = creer_jeton(alice)
    compagnon = porteur(secret)
    depot = deposer(compagnon, "visio")
    fichier, meta = terminer(file_capture, comptes, depot, diarisation=True)
    assert lire(compagnon, depot[0])["compte_rendu"] == "a_faire"
    assert lire(compagnon, depot[0])["voix"] == "pretes"

    rapport = {**meta, "id": docid.nouveau(), "type": "report",
               "source_transcript": fichier.name, "source_document_id": meta["id"]}
    fichier.with_name("rapport.md").write_text(f"---\n{yaml.safe_dump(rapport)}---\n\nExtrait du rapport à ne pas envoyer.",
                                              encoding="utf-8")
    library.reindex()
    assert lire(compagnon, depot[0])["compte_rendu"] == "pret"
    library.ecrire_champ_meta(fichier, "report_error", "Cause privée")
    assert lire(compagnon, depot[0])["compte_rendu"] == "a_refaire"

    reponse = alice.post(f"/api/transcript/{fichier.name}/report/jobs", params={"view_scope": "all"},
                         json={"llm_provider": "mlx"})
    assert reponse.status_code == 200, reponse.text
    assert lire(compagnon, depot[0])["compte_rendu"] == "redaction"
    assert "Extrait du rapport" not in compagnon.get("/api/jobs").text
    assert "Cause privée" not in compagnon.get("/api/jobs").text


def test_capture_hors_historique_ou_reunion_archivee(file_capture, comptes, monkeypatch):
    _, secret = creer_jeton(connecte("alice"))
    compagnon = porteur(secret)
    ancienne = deposer(compagnon, "ancienne")
    terminer(file_capture, comptes, ancienne)
    recente = deposer(compagnon, "recente")
    fichier, _ = terminer(file_capture, comptes, recente)
    monkeypatch.setattr(api_main.config, "MAX_JOB_HISTORY", 1)

    [ligne] = compagnon.get("/api/jobs").json()["traitements"]
    assert ligne["id"] == recente[0]
    assert ligne["capture"]["transcription"] == "pret"
    assert library.archive(fichier.name)
    assert lire(compagnon, recente[0]) == {"transcription": "indisponible"}


def test_le_deplacement_suit_la_portee_et_la_provenance(file_capture, comptes):
    _, secret = creer_jeton(connecte("alice"))
    compagnon = porteur(secret)
    depot = deposer(compagnon, "visio")
    fichier, _ = terminer(file_capture, comptes, depot)
    destination = connecte("alice").post("/api/projects", json={"name": "Ateliers"}).json()["id"]
    library.move_to_project_id(fichier.name, destination)
    assert lire(compagnon, depot[0])["project_id"] == destination

    projet_prive = connecte("bruno").post("/api/projects", json={"name": "Projet de Bruno"}).json()["id"]
    library.move_to_project_id(fichier.name, projet_prive)
    assert lire(compagnon, depot[0]) == {"transcription": "indisponible"}


def test_les_etats_restent_lies_au_transcript_de_la_capture(file_capture, comptes):
    alice = connecte("alice")
    _, secret = creer_jeton(alice)
    _, secret_autre = creer_jeton(alice, "Autre appareil")
    compagnon, autre = porteur(secret), porteur(secret_autre)
    premiere = deposer(compagnon, "visio")
    _, meta = terminer(file_capture, comptes, premiere)
    seconde = deposer(autre, "autre visio")
    fichier, _ = terminer(file_capture, comptes, seconde, diarisation=True, meeting_id=meta["meeting_id"])
    reponse = alice.post(f"/api/transcript/{fichier.name}/report/jobs", params={"view_scope": "all"},
                         json={"llm_provider": "mlx"})
    assert reponse.status_code == 200, reponse.text
    assert lire(compagnon, premiere[0])["voix"] == "a_refaire"
    assert lire(compagnon, premiere[0])["compte_rendu"] == "a_faire"
    assert lire(autre, seconde[0])["compte_rendu"] == "redaction"
