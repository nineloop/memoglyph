"""Mise à jour d'une racine synthétique au format de la v1.3.1."""

from __future__ import annotations

import json
import os
import sqlite3
import threading
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from api import auth, file_processus, portee
from api import main as api_main
from api.jobs import JobManager
from core import docid, library
from tools import sauvegarder


pytestmark = [pytest.mark.integration, pytest.mark.sans_session]
_ID = "0a1b2c3d4e5f"
_MOT_DE_PASSE = "un mot de passe solide"


@pytest.fixture
def ancienne_installation(tmp_path, isolated_stores, monkeypatch):
    racine = tmp_path
    releve = racine / ".memoglyph-traitements.json"
    uploads = racine / ".cache/uploads"
    monkeypatch.setattr(auth, "DB_PATH", racine / "auth.db")
    monkeypatch.setattr(auth, "CODE_PATH", racine / ".memoglyph-installation")
    monkeypatch.setattr(api_main, "UPLOAD_DIR", uploads)
    monkeypatch.setattr(api_main, "jobs", JobManager(releve=releve))
    monkeypatch.setenv("MEMOGLYPH_USAGE_DB", str(racine / "usage.db"))
    monkeypatch.setattr(api_main, "_startup_reindex", lambda: None)
    monkeypatch.setattr(api_main, "_startup_finops", lambda: None)

    alice = auth.creer_compte("alice", _MOT_DE_PASSE, admin=True)
    projet = portee.creer_non_classe(alice.identifiant)
    dossier, _ = portee.projet(alice, projet.id, ecriture=True)
    contenu = (f"---\nid: {docid.nouveau()}\nmeeting_id: {docid.nouveau()}\nproject_id: {projet.id}\n"
               "title: Une réunion publiée\n---\n\nUne transcription.\n"
               "\n## Compte rendu\n\nUn compte rendu existant.\n")
    reunion = dossier / "reunion-publiee.md"
    reunion.write_text(contenu, encoding="utf-8")
    library.sync_file(reunion)
    source = uploads / _ID / "audio.wav"
    source.parent.mkdir(parents=True)
    source.write_bytes(b"audio synthetique")
    releve.write_text(json.dumps({"pid": 876543, "traitements": [
        {"id": _ID, "nature": "transcription", "statut": "running",
         "progression": 0.4, "depuis": "11:20"},
    ]}), encoding="utf-8")

    with closing(sqlite3.connect(racine / "auth.db")) as con, con:
        con.execute("DROP TABLE IF EXISTS envois_termines")
    with closing(sqlite3.connect(racine / "usage.db")) as con:
        pass
    assert not (racine / "file.sqlite").exists()
    return racine, reunion, source, releve, alice


def _session(client: TestClient, identifiant: str = "alice") -> None:
    reponse = client.post("/api/auth/connexion", json={"identifiant": identifiant, "mot_de_passe": _MOT_DE_PASSE})
    assert reponse.status_code == 200


@pytest.mark.parametrize("avec_releve", [True, False])
def test_v131_reprise_manuelle_et_idempotente(ancienne_installation, monkeypatch, avec_releve) -> None:
    racine, reunion, source, releve, alice = ancienne_installation
    ancien_releve = releve.read_bytes()
    if not avec_releve:
        # La v1.3.1 peut avoir effacé le relevé à l'arrêt forcé.
        releve.unlink()
    ancien_contenu = reunion.read_bytes()
    appels = []
    lance = threading.Event()

    def calculer(_base, traitement, *_):
        appels.append(traitement.depot.id)
        lance.set()
        return file_processus.IssueProcessus("echec", "Fin de l’essai synthétique")

    monkeypatch.setattr(file_processus, "executer", calculer)
    with TestClient(api_main.app) as client:
        _session(client)
        file = api_main.app.state.file_service.base
        traitement = file.lire(_ID, alice.id)
        assert traitement.etat == "a_reprendre"
        assert traitement.depot.options.moteur == "whisper"
        assert not file.a_traiter()
        assert (racine / "traitements" / _ID / "source" / source.name).read_bytes() == source.read_bytes()
        assert client.get(f"/api/jobs/{_ID}").json()["etat_file"] == "a_reprendre"
        copie_releve = racine / "traitements/.releve-v1.3.1.json"
        assert copie_releve.exists() == avec_releve
        if avec_releve:
            assert copie_releve.read_bytes() == ancien_releve
        reunions = client.get("/api/meetings").json()
        assert len(reunions) == 1

    with closing(sqlite3.connect(racine / "file.sqlite")) as con:
        assert con.execute("PRAGMA journal_mode").fetchone() == ("wal",)
    with TestClient(api_main.app) as client:
        _session(client)
        file = api_main.app.state.file_service.base
        assert file.lister(alice.id, None, historique=10) == [traitement]
        assert not file.a_traiter()
        assert appels == []
        assert reunion.read_bytes() == ancien_contenu
        assert client.get("/api/meetings").json() == reunions
        assert client.post(f"/api/jobs/{_ID}/abandon").json()["statut"] == "annule"
        assert client.post(f"/api/jobs/{_ID}/restart").status_code == 200
        assert lance.wait(3)
        assert appels == [_ID]


@pytest.mark.parametrize("ambiguite", ["deux comptes", "fichier antérieur au compte", "lien physique"])
def test_v131_ne_confie_pas_un_envoi_sans_proprietaire_a_un_compte(ancienne_installation, ambiguite) -> None:
    racine, _, source, _, _ = ancienne_installation
    if ambiguite == "deux comptes":
        auth.creer_compte("bruno", _MOT_DE_PASSE)
        auth.desactiver_compte("bruno")
    elif ambiguite == "fichier antérieur au compte":
        os.utime(source, (0, 0))
    else:
        os.link(source, racine / "autre-fichier.wav")
    with TestClient(api_main.app) as client:
        _session(client)
        assert client.get(f"/api/jobs/{_ID}").status_code == 404
        assert client.post(f"/api/jobs/{_ID}/restart").status_code == 404
        assert source.read_bytes() == b"audio synthetique"


def test_sauvegarde_v131_emporte_le_releve_et_le_fichier(ancienne_installation, tmp_path_factory, monkeypatch) -> None:
    racine, reunion, source, releve, _ = ancienne_installation
    monkeypatch.setattr(sauvegarder, "memoglyph_tourne", lambda _: None)
    archive = sauvegarder.sauvegarder(racine, tmp_path_factory.mktemp("sauvegardes"))
    cible = tmp_path_factory.mktemp("restauration")
    sauvegarder.restaurer(archive, cible)
    for chemin in (reunion, source, releve):
        assert (cible / chemin.relative_to(racine)).read_bytes() == chemin.read_bytes()
    assert not (cible / "file.sqlite").exists()

    relais = cible / source.relative_to(racine)
    relais.write_bytes(b"modifie apres restauration")
    sauvegarder.restaurer(archive, cible, forcer=True)
    assert relais.read_bytes() == source.read_bytes()
    anciens = list(cible.glob(".avant-restauration-*/"))
    assert len(anciens) == 1
    assert (anciens[0] / source.relative_to(racine)).read_bytes() == b"modifie apres restauration"
