"""Relancer la diarisation depuis l'audio conservé, sans retranscrire."""

from __future__ import annotations

from threading import Event

import pytest
from fastapi.testclient import TestClient

from api import file_processus, relance_voix, traitement_enfant
from api import main as api_main
from api.file_attente import FileAttente
from core import diarization, docid, library, media, projects, provenance, resources
from core.writer_md import _yaml_frontmatter
from tests.integration.test_file_attente_api import _attendre, _session, installation  # noqa: F401 — fixture de la file réelle

pytestmark = [pytest.mark.integration, pytest.mark.sans_session, pytest.mark.usefixtures("installation")]

CORPS = b"\r\n\r\n# Reunion\r\n\r\n[00:00:02] Premiere  phrase.\r\n\r\n[00:00:02] Deuxieme phrase.  \r\n"


def _document(nom="reunion.md", **meta):
    dossier, projet = projects.personal_inbox(library.OUTPUT_DIR, "alice")
    fichier = dossier / nom
    identite = {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": projet.id}
    fichier.write_bytes(_yaml_frontmatter({
        **identite, "title": "Reunion", "date": "2026-12-11", "duration": "00:00:04", "diarization": False, **meta,
    }).encode() + CORPS)
    library.sync_file(fichier)
    return fichier, identite


def _relancer(client, identite):
    return client.post("/api/transcript/reunion.md/speakers/jobs", params={"view_scope": identite["project_id"]})


def test_la_vue_exclut_le_transcript_interrompu():
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        fichier, identite = _document(interrupted=True)
        avant = fichier.read_bytes()
        reponse = alice.get(f"/api/meetings/{identite['meeting_id']}", params={"view_scope": identite["project_id"]})
        assert reponse.status_code == 200
        assert reponse.json()["voix_a_refaire"] is False
        assert not reponse.json()["relance_voix_possible"]
        library.reindex()
        [apres_reindexation] = alice.get("/api/meetings", params={"view_scope": identite["project_id"]}).json()
        assert apres_reindexation["voix_a_refaire"] is False
        assert not apres_reindexation["relance_voix_possible"]
        refus = _relancer(alice, identite)
        assert refus.status_code == 409
        assert refus.json()["code"] == "voices.redo.interrupted"
        assert fichier.read_bytes() == avant
        assert alice.get("/api/jobs").json()["traitements"] == []


def test_la_liste_ne_parcourt_les_markdowns_qu_une_fois(calcul_local, monkeypatch):
    parcours = []
    iter_md = library._iter_md

    def compter():
        parcours.append(True)
        return iter_md()

    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        for nom in ("reunion.md", "autre.md", "troisieme.md"):
            _fichier, identite = _document(nom)
            _audio(identite)
        monkeypatch.setattr(library, "_iter_md", compter)
        liste = alice.get("/api/meetings", params={"view_scope": identite["project_id"]}).json()
        assert len(liste) == 3
        assert all(reunion["relance_voix_possible"] for reunion in liste)
        assert len(parcours) == 1


def test_un_audio_homonyme_ou_d_ecoute_ne_suffit_pas():
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        fichier, identite = _document()
        audio = media.faithful_path(fichier.name, root=library.OUTPUT_DIR)
        audio.parent.mkdir(parents=True, exist_ok=True)
        audio.write_bytes(b"homonyme")
        ecoute = media.audio_path(identite["id"], root=library.OUTPUT_DIR)
        ecoute.write_bytes(b"audio compresse")
        reponse = _relancer(alice, identite)
        assert reponse.status_code == 409
        assert reponse.json()["code"] == "voices.redo.audioMissing"
        assert alice.get("/api/jobs").json()["traitements"] == []


class ArretEnfant(RuntimeError):
    """Simule la perte du processus après une écriture et avant sa confirmation."""


@pytest.fixture
def calcul_local(monkeypatch):
    def calculer(base, traitement, cle, _verrou, publier, _arret):
        def evenement(donnees):
            publier(file_processus.EvenementProcessus.model_validate(donnees))

        try:
            traitement_enfant.executer(FileAttente(base), traitement, cle, evenement)
        except ArretEnfant:
            return file_processus.IssueProcessus("a_reprendre")
        except relance_voix.RelanceVoixRefusee as exc:
            return file_processus.IssueProcessus("echec", str(exc), exc.code)
        return file_processus.IssueProcessus("termine")

    def convertir(chemin, cache, *, atomique):
        assert atomique
        cache.mkdir(parents=True, exist_ok=True)
        wav = cache / f"{chemin.stem}.wav"
        wav.write_bytes(chemin.read_bytes())
        return wav

    monkeypatch.setattr(file_processus, "executer", calculer)
    monkeypatch.setattr(relance_voix, "installation_disponible", lambda: True)
    monkeypatch.setattr(media, "to_wav16k", convertir)
    monkeypatch.setattr(media, "probe_duration", lambda _chemin: 4.0)
    monkeypatch.setattr(relance_voix.semantic, "index_name", lambda _nom: None)
    monkeypatch.setattr(relance_voix.voiceprint, "index_name", lambda _nom: None)


def _audio(identite, *, original=False):
    racine = library.OUTPUT_DIR
    dossier = racine / ".audio" / "originals"
    chemin = dossier / f"{identite['id']}.wav" if original else media.faithful_path(identite["id"], root=racine)
    chemin.parent.mkdir(parents=True, exist_ok=True)
    chemin.write_bytes(b"audio fictif")
    return chemin


def _deposer(alice, identite):
    envoi = _relancer(alice, identite)
    assert envoi.status_code == 200, envoi.text
    return envoi.json()["job_id"]


def test_relance_deux_lignes_a_la_meme_heure_et_corps_identique(calcul_local, monkeypatch):
    appels, empreintes, index = [], [], []
    terminer = Event()

    def diariser(wav, _jeton, **_options):
        assert wav.read_bytes() == b"original"
        appels.append(wav)
        assert terminer.wait(5)
        return diarization.DiarizeResult([diarization.SpeakerTurn(1.75, 2.25, "brut")], {"brut": [1.0]})

    monkeypatch.setattr(diarization, "diarize", diariser)
    monkeypatch.setattr(relance_voix.voiceprint, "save_embeddings",
                        lambda nom, vecteurs, **_options: empreintes.append((nom, vecteurs)))
    monkeypatch.setattr(relance_voix.semantic, "index_name", index.append)
    monkeypatch.setattr(relance_voix.voiceprint, "index_name", index.append)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        fichier, identite = _document(diarization_error="ancienne raison")
        fichier.write_bytes(fichier.read_bytes().replace(b"---\r\n\r\n#", b"champ_personnalise: null\n---\r\n\r\n#", 1))
        _audio(identite)
        original = _audio(identite, original=True)
        original.write_bytes(b"original")
        avant = alice.get(f"/api/meetings/{identite['meeting_id']}", params={"view_scope": identite["project_id"]}).json()
        assert avant["voix_a_refaire"] and avant["relance_voix_possible"]
        with resources.heavy(label="test"):
            job = _deposer(alice, identite)
            en_attente = _attendre(alice, job, "en_attente")
            [suivi] = alice.get("/api/jobs").json()["traitements"]
            assert en_attente["document_id"] == suivi["document_id"] == identite["id"]
            bruno = TestClient(api_main.app)
            _session(bruno, "bruno")
            assert bruno.get(f"/api/jobs/{job}").status_code == 404
            assert bruno.get("/api/jobs").json()["traitements"] == []
            second = _relancer(alice, identite)
            assert second.status_code == 409
            assert second.json()["code"] == "voices.redo.duplicate"

        try:
            en_cours = _attendre(alice, job, "en_cours")
            [suivi] = alice.get("/api/jobs").json()["traitements"]
            assert en_cours["document_id"] == suivi["document_id"] == identite["id"]
        finally:
            terminer.set()
        termine = _attendre(alice, job, "termine")
        assert termine["nature"] == "relance-voix"
        assert termine["meeting"]["meeting_id"] == identite["meeting_id"]
        doc = relance_voix.lire(fichier)
        assert doc.corps.count(b"**Speaker 1** [00:00:02]") == 2
        assert doc.corps.replace(b"**Speaker 1** ", b"") == CORPS
        assert doc.meta["diarization"] is True
        assert doc.meta["n_speakers"] == 1
        assert "diarization_error" not in doc.meta
        assert "champ_personnalise" in doc.meta and doc.meta["champ_personnalise"] is None
        assert doc.meta["pipeline"]["diarization"]["model"] == diarization.DIARIZATION_MODEL
        apres = alice.get(f"/api/meetings/{identite['meeting_id']}", params={"view_scope": identite["project_id"]}).json()
        assert apres["diarization"] and not apres["voix_a_refaire"]

    [wav] = appels
    assert wav.name == original.name
    assert not wav.parents[1].exists()
    assert original.read_bytes() == b"original"
    assert empreintes == [(identite["id"], {"Speaker 1": [1.0]})]
    assert index == [fichier.name, fichier.name]


@pytest.mark.parametrize("reprendre", [False, True], ids=["direct", "reprise"])
def test_relance_fond_la_petite_voix_et_ecarte_son_empreinte(calcul_local, monkeypatch, reprendre):
    corps = b'\n# Reunion\n\n[00:00:02] Voix A.\n[00:03:20] Petite phrase.\n[00:03:26] Voix B.\n'
    tours = [diarization.SpeakerTurn(0, 200, "A"), diarization.SpeakerTurn(200, 206, "PETITE"),
             diarization.SpeakerTurn(210, 500, "B")]
    calculs, empreintes = [], []

    def diariser(*_args, **_kw):
        calculs.append(True)
        return diarization.DiarizeResult(tours, {"A": [1.0], "PETITE": [2.0], "B": [3.0]})

    ecrire = relance_voix._ecrire

    def interrompre_avant_ecriture(*_args):
        monkeypatch.setattr(relance_voix, "_ecrire", ecrire)
        raise ArretEnfant

    monkeypatch.setattr(media, "probe_duration", lambda _chemin: 500.0)
    monkeypatch.setattr(diarization, "diarize", diariser)
    monkeypatch.setattr(relance_voix.voiceprint, "save_embeddings",
                        lambda _nom, vecteurs, **_kw: empreintes.append(vecteurs))
    if reprendre:
        monkeypatch.setattr(relance_voix, "_ecrire", interrompre_avant_ecriture)

    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        fichier, identite = _document()
        fichier.write_bytes(fichier.read_bytes().replace(CORPS, corps))
        _audio(identite)
        job = _deposer(alice, identite)
        if reprendre:
            _attendre(alice, job, "a_reprendre")
            assert relance_voix.lire(fichier).corps == corps
            assert alice.post(f"/api/jobs/{job}/restart").status_code == 200
        _attendre(alice, job, "termine")
        relu = relance_voix.lire(fichier)

    assert relu.meta["n_speakers"] == 2
    assert b"**Speaker 1** [00:03:20] Petite phrase." in relu.corps
    assert b"**Speaker 2** [00:03:26] Voix B." in relu.corps
    assert relu.corps.replace(b"**Speaker 1** ", b"").replace(b"**Speaker 2** ", b"") == corps
    assert empreintes == [{"Speaker 1": [1.0], "Speaker 2": [3.0]}]
    assert calculs == [True]
    pipeline = relu.meta["pipeline"]
    assert pipeline["diarization"]["small_speakers_removed"] == ["PETITE"]
    assert pipeline["diarization"]["merge_version"] == provenance.DIARIZATION_MERGE_VERSION
    assert provenance._seal({k: v for k, v in pipeline.items() if k != "fingerprint"}) == pipeline


@pytest.mark.parametrize(("cas", "code"), [
    ("installation", "setup"), ("heures", "timestamps"),
    ("empreinte", "audioDigest"), ("aucune", "noVoices"), ("panne", "failed"),
    ("modifie", "changed"), ("deplace", "changed"),
])
def test_refus_et_echecs_preservent_les_mots(calcul_local, monkeypatch, cas, code):
    appels = []

    def diariser(wav, _jeton, **_options):
        assert wav.is_file()
        appels.append(wav)
        if cas == "panne":
            raise RuntimeError("panne du modèle")
        if cas == "aucune":
            return diarization.DiarizeResult([], {})
        if cas == "modifie":
            fichier.write_bytes(avant + b"\r\nAjout concurrent\r\n")
        if cas == "deplace":
            fichier.rename(deplace)
        return diarization.DiarizeResult([diarization.SpeakerTurn(0.0, 4.0, "brut")], {})

    monkeypatch.setattr(diarization, "diarize", diariser)
    monkeypatch.setattr(media, "pcm_sha256", lambda _wav: "2" * 64)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        meta = {"pipeline": {"audio": {"input_pcm_sha256": "1" * 64}}} if cas == "empreinte" else {}
        fichier, identite = _document(**meta)
        deplace = fichier.with_name("deplace.md")
        _audio(identite)
        if cas == "heures":
            fichier.write_bytes(fichier.read_bytes().replace(b"[00:00:02] Deuxieme", b"Deuxieme"))
        if cas == "installation":
            monkeypatch.setattr(relance_voix, "installation_disponible", lambda: False)
        avant = fichier.read_bytes()
        if cas in ("installation", "heures"):
            envoi = _relancer(alice, identite)
            assert envoi.status_code == 409
            assert envoi.json()["code"] == f"voices.redo.{code}"
            assert fichier.read_bytes() == avant
            assert appels == []
            return

        job = _deposer(alice, identite)
        echec = _attendre(alice, job, "echec")
        assert echec["erreur_code"] == f"voices.redo.{code}"
        if cas == "modifie":
            assert fichier.read_bytes() == avant + b"\r\nAjout concurrent\r\n"
        elif cas == "deplace":
            assert not fichier.exists()
            assert deplace.read_bytes() == avant
        else:
            assert relance_voix.lire(fichier).corps == CORPS
            assert relance_voix.lire(fichier).meta["diarization_error"]
        assert bool(appels) is (cas != "empreinte")
        if appels:
            assert not appels[0].parents[1].exists()


def test_un_invite_et_un_autre_compte_ne_relancent_pas(calcul_local):
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        _fichier, identite = _document()
        _audio(identite)
        assert alice.post("/api/partages", json={
            "type": "projet", "cible": identite["project_id"], "invite": "bruno",
        }).status_code == 201
        bruno = TestClient(api_main.app)
        _session(bruno, "bruno")
        assert _relancer(bruno, identite).status_code == 404
        ouvert = bruno.get(f"/api/meetings/{identite['meeting_id']}", params={"view_scope": "shared"}).json()
        assert ouvert["voix_a_refaire"] and not ouvert["relance_voix_possible"]
        assert ouvert["relance_voix_indisponible"] == "voices.redo.readOnly"
        assert bruno.post("/api/transcript/reunion.md/speakers/jobs", params={"view_scope": "shared"}).status_code == 404
        assert alice.get("/api/jobs").json()["traitements"] == []
        assert bruno.get("/api/jobs").json()["traitements"] == []


def test_redemarrage_apres_ecriture_acheve_sans_recalcul(calcul_local, monkeypatch):
    appels, finalisations = [], []
    finaliser = relance_voix._finaliser

    def diariser(wav, _jeton, **_options):
        appels.append(wav)
        return diarization.DiarizeResult([diarization.SpeakerTurn(0.0, 4.0, "brut")], {})

    def interrompre_une_fois(doc, voix):
        finalisations.append(doc.fichier)
        if len(finalisations) == 1:
            raise ArretEnfant
        return finaliser(doc, voix)

    monkeypatch.setattr(diarization, "diarize", diariser)
    monkeypatch.setattr(relance_voix, "_finaliser", interrompre_une_fois)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        fichier, identite = _document()
        _audio(identite)
        job = _deposer(alice, identite)
        _attendre(alice, job, "a_reprendre")
        apres = fichier.read_bytes()
        assert relance_voix.lire(fichier).meta["diarization"]

    # Un arrêt brutal ne passe pas dans le nettoyage du premier enfant.
    [wav] = appels
    wav.parent.mkdir(parents=True, exist_ok=True)
    wav.write_bytes(b"reliquat de l'arret")
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        [suivi] = alice.get("/api/jobs").json()["traitements"]
        assert suivi["etat_file"] == "a_reprendre"
        assert suivi["document_id"] == identite["id"]
        assert alice.post(f"/api/jobs/{job}/restart").status_code == 200
        _attendre(alice, job, "termine")
        assert fichier.read_bytes() == apres

    assert len(appels) == 1
    assert not wav.parents[1].exists()
    assert finalisations == [fichier, fichier]
