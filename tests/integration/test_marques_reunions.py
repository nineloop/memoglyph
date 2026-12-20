"""Les marques de la liste viennent des documents autorisés de chaque réunion."""

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from yaml import safe_dump

from api import auth, marques_reunions
from api.main import app
from core import docid, library, projects
from tests.conftest import COMPTE_DE_TEST

pytestmark = pytest.mark.integration
MOT_DE_PASSE = "un mot de passe solide"
AVIS_GENERES = "<!-- memoglyph:generated-notices -->"


@pytest.fixture
def biblio(isolated_stores):
    sortie = isolated_stores["output_dir"]
    inbox = projects.create(sortie, name=projects.INBOX_NAME, kind="inbox", owner=COMPTE_DE_TEST)
    return sortie, inbox.id


def _document(dossier, projet, nom, *, reunion=None, source=None, corps=None, **meta):
    identifiant = docid.nouveau()
    reunion = reunion or docid.nouveau()
    entete = {"id": identifiant, "meeting_id": reunion, "project_id": projet, "title": nom,
              "sensitivity": "standard", "language": "fr", **meta}
    if source:
        entete.update(type="report", source_document_id=source, source_transcript="transcript.md")
    (dossier / nom).write_text(
        f"---\n{safe_dump(entete, allow_unicode=True)}---\n\n"
        + (corps if corps is not None else "[00:00:01] Corps fictif.\n"),
        encoding="utf-8",
    )
    return identifiant, reunion


def _liste(client, portee):
    reponse = client.get("/api/meetings", params={"view_scope": portee})
    assert reponse.status_code == 200, reponse.text
    return {reunion["id"]: reunion for reunion in reponse.json()}


def _partager_projet(tmp_path, monkeypatch, projet_id):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "auth.db")
    for nom in ("alice", "bruno"):
        auth.creer_compte(nom, MOT_DE_PASSE)
    alice, bruno = TestClient(app), TestClient(app)
    for client, nom in ((alice, "alice"), (bruno, "bruno")):
        assert client.post("/api/auth/connexion", json={"identifiant": nom, "mot_de_passe": MOT_DE_PASSE}).status_code == 200
    partage = alice.post("/api/partages", json={"type": "projet", "cible": projet_id, "invite": "bruno"})
    assert partage.status_code == 201
    return bruno


def test_un_dossier_sans_manifeste_garde_les_marques_du_transcript(isolated_stores, monkeypatch):
    sortie = isolated_stores["output_dir"]
    dossier = sortie / "Sans manifeste"
    dossier.mkdir()
    cause = "Échec fictif dans un ancien dossier."
    _, reunion = _document(dossier, None, "transcript.md", report_error=cause)
    _, reunion_racine = _document(sortie, None, "homonyme.md", report_error="Erreur de la racine.")
    _document(dossier, None, "homonyme.md", report_error="Autre fichier.")
    library.sync_file(dossier / "transcript.md")
    library.sync_file(sortie / "homonyme.md")
    library.ecrire_champ_meta(dossier / "transcript.md", "sensitivity", "confidential")
    assert any(p["name"] == dossier.name and p["id"] is None for p in library.projects())
    monkeypatch.setattr(library, "_iter_md", lambda: [
        dossier / "homonyme.md", dossier / "transcript.md", sortie / "homonyme.md",
    ])

    reunions = marques_reunions.enrichir(library.list_meetings(), ecriture=True)
    liste = {ligne["id"]: ligne for ligne in reunions}
    assert liste[reunion]["project_id"] is None
    assert liste[reunion]["voix_a_refaire"] is True
    assert liste[reunion]["report_error"] == cause
    assert liste[reunion]["sensitivity_effective"] == "confidential"
    assert liste[reunion_racine]["report_error"] == "Erreur de la racine."


def test_sensibilite_effective_identique_a_la_vue_du_transcript(biblio):
    sortie, projet = biblio
    _, reunion = _document(sortie, projet, "transcript.md", diarization=True)
    library.reindex()
    library.set_sensitivity("transcript.md", "confidential")

    client = TestClient(app)
    detail = client.get("/api/transcript/transcript.md", params={"view_scope": projet}).json()
    assert detail["meta"]["sensitivity"] == "standard"
    assert _liste(client, projet)[reunion]["sensitivity_effective"] == detail["sensitivity_effective"] == "confidential"


def test_echec_du_compte_rendu_lu_dans_le_transcript_retenu_puis_leve(biblio):
    sortie, projet = biblio
    cause = "Le modèle n’a produit aucun compte rendu."
    source, reunion = _document(sortie, projet, "transcript.md", diarization=True, report_error=cause)
    _document(sortie, projet, "rapport-existant.md", reunion=reunion, source=source)
    library.reindex()

    client = TestClient(app)
    fautive = _liste(client, projet)[reunion]
    assert fautive["report_error"] == cause
    assert [document["name"] for document in fautive["reports"]] == ["rapport-existant.md"]
    library.ecrire_champ_meta(sortie / "transcript.md", "report_error", None)
    assert _liste(client, projet)[reunion]["report_error"] is None


def test_compte_extrait_de_l_avis_genere_du_compte_rendu_prefere(biblio):
    sortie, projet = biblio
    source, reunion = _document(sortie, projet, "transcript.md", diarization=True)
    _document(sortie, projet, "rapport-ancien.md", reunion=reunion, source=source,
              corps=f"# Rapport antérieur\n\n{AVIS_GENERES}\n- Citations à vérifier : 9.\n")
    _document(sortie, projet, "rapport-recent.md", reunion=reunion, source=source,
              corps=f"# Rapport préféré\n\n- Citations à vérifier : 7.\n\n{AVIS_GENERES}\n- Citations à vérifier : 2.\n",
              unsupported_numbers=["un autre avertissement"])
    os.utime(sortie / "rapport-ancien.md", (10, 10))
    anglais, reunion_en = _document(sortie, projet, "transcript-en.md", diarization=True)
    _document(sortie, projet, "rapport-en.md", reunion=reunion_en, source=anglais,
              corps=f"# Report\n\n{AVIS_GENERES}\n- Citations to check: 1.\n", language="en")
    ancien, reunion_ancienne = _document(sortie, projet, "transcript-archive.md", diarization=True)
    _document(sortie, projet, "rapport-archive.md", reunion=reunion_ancienne, source=ancien,
              corps="# Ancien format\n\n- Citations à vérifier : 8.\n", citation_warnings=["sans compte durable"])
    _, sans_rapport = _document(sortie, projet, "transcript-sans-rapport.md", diarization=True)
    library.reindex()

    liste = _liste(TestClient(app), projet)
    assert liste[reunion]["reports"][0]["name"] == "rapport-recent.md"
    assert liste[reunion]["citations_a_verifier"] == 2
    assert liste[reunion_en]["citations_a_verifier"] == 1
    assert liste[reunion_ancienne]["citations_a_verifier"] is None
    assert liste[sans_rapport]["citations_a_verifier"] is None
    assert "Rapport préféré" not in repr(liste[reunion])


def test_reunion_ultra_confidentielle_dans_un_projet(biblio):
    sortie, _ = biblio
    dossier, projet = projects.create_owned(sortie, name="Projet privé", owner=COMPTE_DE_TEST)
    source, reunion = _document(dossier, projet.id, "transcript.md", diarization=True)
    _document(dossier, projet.id, "rapport.md", reunion=reunion, source=source)
    library.reindex()
    library.set_sensitivity("transcript.md", "ultra_confidential")

    liste = _liste(TestClient(app), projet.id)
    assert liste[reunion]["project_id"] == projet.id
    assert liste[reunion]["sensitivity_effective"] == "ultra_confidential"


@pytest.mark.sans_session
def test_marques_en_lecture_seule_et_une_lecture_du_transcript_autorise(isolated_stores, tmp_path, monkeypatch):
    sortie = isolated_stores["output_dir"]
    dossier, projet = projects.create_owned(sortie, name="Partagé", owner="alice")
    prive, projet_prive = projects.create_owned(sortie, name="Autre projet", owner="alice")
    source, reunion = _document(dossier, projet.id, "transcript.md", report_error="Échec fictif.")
    _document(dossier, projet.id, "rapport.md", reunion=reunion, source=source,
              corps=f"# Rapport partagé\n\n{AVIS_GENERES}\n- Citations à vérifier : 3.\n")
    source_prive, _ = _document(prive, projet_prive.id, "transcript-prive.md", reunion=reunion,
                               report_error="MARQUEUR PRIVE")
    _document(prive, projet_prive.id, "rapport-prive.md", reunion=reunion, source=source_prive,
              corps=f"# Rapport privé\n\n{AVIS_GENERES}\n- Citations à vérifier : 99.\n")
    library.reindex()

    bruno = _partager_projet(tmp_path, monkeypatch, projet.id)

    lectures = []
    ouvrir = Path.open

    def compter(chemin, *args, **kwargs):
        if chemin.suffix == ".md":
            lectures.append(chemin)
        return ouvrir(chemin, *args, **kwargs)

    monkeypatch.setattr(Path, "open", compter)
    partagee = _liste(bruno, "shared")[reunion]
    assert partagee["project_id"] == projet.id
    assert partagee["sensitivity_effective"] == "standard"
    assert partagee["report_error"] == "Échec fictif."
    assert partagee["citations_a_verifier"] == 3
    assert partagee["relance_voix_possible"] is False
    assert partagee["relance_voix_indisponible"] == "voices.redo.readOnly"
    assert lectures == [dossier / "transcript.md"]


@pytest.mark.sans_session
def test_la_liste_partagee_retire_une_reunion_devenue_ultra_confidentielle(isolated_stores, tmp_path, monkeypatch):
    dossier, projet = projects.create_owned(isolated_stores["output_dir"], name="Partagé", owner="alice")
    _, devenue_ultra = _document(dossier, projet.id, "devenue-ultra.md", diarization=True)
    _, voisine = _document(dossier, projet.id, "voisine.md", diarization=True)
    library.reindex()
    bruno = _partager_projet(tmp_path, monkeypatch, projet.id)
    lister = library.list_meetings

    def relever_apres_selection(**kwargs):
        reunions = lister(**kwargs)
        assert {r["id"] for r in reunions} == {devenue_ultra, voisine}
        library.fixer_sensibilite_reunion(devenue_ultra, projet.id, "ultra_confidential")
        return reunions

    monkeypatch.setattr(library, "list_meetings", relever_apres_selection)
    assert set(_liste(bruno, "shared")) == {voisine}
