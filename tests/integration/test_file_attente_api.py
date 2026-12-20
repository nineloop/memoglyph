from __future__ import annotations

import hashlib
import io
import json
import secrets
import sqlite3
import sys
import threading
import time
import uuid
import wave
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from api import auth, file_processus, services_compte, traitement_calcul, traitement_enfant
from api import main as api_main
from api.file_attente import FileAttente, Suivi
from api.jobs import JobManager
from core import library, resources
from core.points_reprise import ResultatTraitement
from tests.integration.test_regeneration_job import reunion


pytestmark = [pytest.mark.integration, pytest.mark.sans_session]
_MOT_DE_PASSE = "un mot de passe solide"


@pytest.fixture
def installation(tmp_path, isolated_stores, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "auth.db")
    monkeypatch.setattr(auth, "CODE_PATH", tmp_path / ".memoglyph-installation")
    monkeypatch.setattr(api_main, "UPLOAD_DIR", tmp_path / "anciens-envois")
    monkeypatch.setattr(api_main, "jobs", JobManager(max_active=1, releve=tmp_path / "releve.json"))
    monkeypatch.setenv("MEMOGLYPH_USAGE_DB", str(tmp_path / "usage.db"))
    monkeypatch.setattr(api_main, "_startup_reindex", lambda: None)
    monkeypatch.setattr(api_main, "_startup_finops", lambda: None)
    auth.creer_compte("alice", _MOT_DE_PASSE, admin=True)
    auth.creer_compte("bruno", _MOT_DE_PASSE)
    return tmp_path


def _session(client: TestClient, identifiant: str) -> None:
    assert client.post("/api/auth/connexion", json={"identifiant": identifiant, "mot_de_passe": _MOT_DE_PASSE}).status_code == 200


def _deposer(client: TestClient, lettre: str) -> str:
    reponse = client.post("/api/transcribe", files={"file": (f"{lettre}.wav", lettre.encode())})
    assert reponse.status_code == 200, reponse.text
    return reponse.json()["job_id"]


def _wav_duree(secondes: int) -> bytes:
    donnees = io.BytesIO()
    with wave.open(donnees, "wb") as wav:
        wav.setparams((1, 1, 8000, 0, "NONE", "not compressed"))
        wav.writeframes(b"\x80" * (secondes * 8000))
    return donnees.getvalue()


@pytest.mark.parametrize("secondes, attendu", [(179, 422), (180, 200)])
def test_duree_minimale_controlee_avant_le_depot(installation, secondes, attendu):
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        assert alice.get("/api/config").json()["min_transcription_seconds"] == 180
        with resources.heavy(label="test"):
            reponse = alice.post("/api/transcribe", files={"file": ("reunion.wav", _wav_duree(secondes))})
            assert reponse.status_code == attendu, reponse.text
            if attendu == 422:
                assert reponse.json() == {
                    "detail": "Enregistrement trop court : il faut au moins 3 minutes pour le transcrire. Celui-ci dure 2 min 59 s.",
                    "code": "audio.too_short",
                    "params": {"minimum_seconds": 180, "duration_seconds": 179},
                }
                assert alice.get("/api/jobs").json()["traitements"] == []
                assert not list((installation / "traitements").iterdir())
                assert api_main.jobs.active_count() == 0
            else:
                assert alice.post(f"/api/jobs/{reponse.json()['job_id']}/cancel").status_code == 200


@pytest.mark.parametrize("secondes, attendu", [(179, 422), (180, 200)])
def test_relance_recontrole_la_duree_du_depot_ancien(installation, monkeypatch, secondes, attendu):
    audio = _wav_duree(secondes)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        with resources.heavy(label="test"):
            # Un dépôt enregistré avant l'introduction du seuil.
            with monkeypatch.context() as ancien:
                ancien.setattr(api_main.config, "DUREE_MIN_TRANSCRIPTION_S", 0)
                depot = alice.post("/api/transcribe", files={"file": ("reunion.wav", audio)})
            assert depot.status_code == 200, depot.text
            job_id = depot.json()["job_id"]
            assert alice.post(f"/api/jobs/{job_id}/cancel").status_code == 200
            reponse = alice.post(f"/api/jobs/{job_id}/restart")
            assert reponse.status_code == attendu, reponse.text
            if attendu == 422:
                assert reponse.json()["code"] == "audio.too_short"
                assert reponse.json()["params"] == {"minimum_seconds": 180, "duration_seconds": 179}
                assert alice.get(f"/api/jobs/{job_id}").json()["etat_file"] == "annule"
                assert (installation / "traitements" / job_id / "source" / "reunion.wav").read_bytes() == audio
            else:
                assert alice.post(f"/api/jobs/{job_id}/cancel").status_code == 200


def _attendre(client: TestClient, job_id: str, etat: str) -> dict:
    limite = time.monotonic() + 5.0
    while time.monotonic() < limite:
        resultat = client.get(f"/api/jobs/{job_id}").json()
        if resultat.get("etat_file") == etat:
            return resultat
        time.sleep(0.005)
    pytest.fail(f"Le traitement n’a pas atteint {etat} : {resultat}")


@pytest.fixture
def transcription_synthetique(monkeypatch):
    options_recues = []

    def calculer(source, *, output_dir, **options):
        options_recues.append(options)
        texte = source.read_text(encoding="utf-8")
        sortie = output_dir / "transcription.md"
        sortie.write_text(texte, encoding="utf-8")
        return sortie, texte

    def executer(base, traitement, cle, _verrou, publier, _arret):
        traitement_enfant.executer(
            FileAttente(base), traitement, cle,
            lambda evenement: publier(file_processus.EvenementProcessus.model_validate(evenement)),
        )
        return file_processus.IssueProcessus("termine")

    monkeypatch.setattr(file_processus, "executer", executer)
    monkeypatch.setattr(traitement_calcul.pipeline, "run", calculer)
    monkeypatch.setattr(traitement_calcul.semantic, "index_name", lambda _nom: None)
    monkeypatch.setattr(traitement_calcul.voiceprint, "index_name", lambda _nom: None)
    return options_recues


def test_un_ancien_client_peut_encore_envoyer_report_on(installation, transcription_synthetique):
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        reponse = alice.post(
            "/api/transcribe", files={"file": ("reunion.wav", b"Texte synthetique.")},
            data={"engine": "whisper", "diarize": "false", "report_on": "true", "timestamps": "false",
                  "sensitivity_level": "ultra_confidential", "llm_provider": "openrouter"},
        )
        assert reponse.status_code == 200, reponse.text
        job = reponse.json()["job_id"]
        resultat = _attendre(alice, job, "termine")
        assert resultat["result"]["content"] == "Texte synthetique."
        assert resultat["etapes"] == 2
        [suivi] = alice.get("/api/jobs").json()["traitements"]
        assert suivi["id"] == job

    [options] = transcription_synthetique
    assert options["timestamps"] is False
    assert "report_on" not in options


def test_un_ancien_depot_avec_rapport_se_relit_et_transcrit(installation, transcription_synthetique):
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        with resources.heavy(label="test"):
            reponse = alice.post("/api/transcribe", files={"file": ("reunion.wav", b"Texte en file.")},
                                  data={"engine": "whisper", "diarize": "false"})
            assert reponse.status_code == 200, reponse.text
            job = reponse.json()["job_id"]
            with closing(sqlite3.connect(installation / "file.sqlite")) as db, db:
                [ligne] = db.execute("SELECT depot FROM traitements WHERE id = ?", (job,)).fetchone()
                depot = json.loads(ligne)
                depot["options"]["rapport"] = True
                depot["plan"] = ["transcription", "extraction", "organisation", "redaction", "ecriture"]
                db.execute("UPDATE traitements SET depot = ? WHERE id = ?", (json.dumps(depot), job))

            assert _attendre(alice, job, "en_attente")["etapes"] == 2

        assert _attendre(alice, job, "termine")["result"]["content"] == "Texte en file."

    [options] = transcription_synthetique
    assert "report_on" not in options


def test_le_compte_rendu_en_attente_identifie_son_transcript(installation) -> None:
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        nom = reunion(library.OUTPUT_DIR, "alice")
        [transcript] = library.list_transcripts()
        with resources.heavy(label="test"):
            depot = alice.post(f"/api/transcript/{nom}/report/jobs", params={"view_scope": "all"},
                              json={"llm_provider": "mlx"})
            assert depot.status_code == 200
            job = depot.json()["job_id"]
            try:
                etat = _attendre(alice, job, "en_attente")
                [ligne] = alice.get("/api/jobs").json()["traitements"]
                assert etat["document_id"] == ligne["document_id"] == transcript["id"]
                assert ligne["meeting"] is None
                bruno = TestClient(api_main.app)
                _session(bruno, "bruno")
                assert bruno.get(f"/api/jobs/{job}").status_code == 404
                assert bruno.get("/api/jobs").json()["traitements"] == []
            finally:
                assert alice.post(f"/api/jobs/{job}/cancel").status_code == 200


def test_depot_file_annulation_et_relance_sans_renvoi(installation, monkeypatch) -> None:
    recus = []

    def calculer(base, traitement, _cle, _verrou, _publier, _arret):
        dossier = base.parent / "traitements" / traitement.depot.id
        recus.append((dossier / "source" / traitement.depot.options.fichier).read_bytes())
        (dossier / "resultat.json").write_text(ResultatTraitement(resultat={"name": "réunion.md"}).model_dump_json())
        return file_processus.IssueProcessus("termine")

    monkeypatch.setattr(file_processus, "executer", calculer)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        with resources.heavy(label="test"):
            premier = _deposer(alice, "a")
            second = _deposer(alice, "b")
            attente = _attendre(alice, second, "en_attente")
            assert attente["position"] == 2
            assert alice.post(f"/api/jobs/{premier}/cancel").status_code == 200
            assert _attendre(alice, premier, "annule")["position"] is None
            assert (installation / "traitements" / premier / "source" / "a.wav").read_bytes() == b"a"

            bruno = TestClient(api_main.app)
            _session(bruno, "bruno")
            assert bruno.get(f"/api/jobs/{premier}").status_code == 404
            assert bruno.post(f"/api/jobs/{premier}/restart").status_code == 404
            assert alice.post(f"/api/jobs/{premier}/restart").status_code == 200

        assert _attendre(alice, premier, "termine")["result"] == {"name": "réunion.md"}
        _attendre(alice, second, "termine")
        assert recus == [b"a", b"b"]


def test_blocage_libere_le_creneau_et_conserve_la_raison(installation, monkeypatch) -> None:
    execute = threading.Event()
    debloque = threading.Event()

    def calculer(base, traitement, _cle, _verrou, _publier, _arret):
        if traitement.depot.options.fichier == "a.wav":
            execute.set()
            assert debloque.wait(4)
            return file_processus.IssueProcessus("bloque", "Étape sans progrès", "job.progress.timeout")
        dossier = base.parent / "traitements" / traitement.depot.id
        (dossier / "resultat.json").write_text(ResultatTraitement(resultat={"name": "b.md"}).model_dump_json())
        return file_processus.IssueProcessus("termine")

    monkeypatch.setattr(file_processus, "executer", calculer)
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        a = _deposer(alice, "a")
        assert execute.wait(3)
        try:
            b = _deposer(alice, "b")
            with pytest.raises(resources.ResourcesBusy), resources.heavy(wait=0, label="compte rendu"):
                pytest.fail("Le compte rendu a démarré pendant le traitement de la file")
            assert _attendre(alice, b, "en_attente")["titulaire_depuis"] is not None
            assert alice.post(f"/api/jobs/{a}/cancel").status_code == 409
            releve = json.loads((installation / "releve.json").read_text())
            assert releve["traitements"][0]["id"] == a
        finally:
            debloque.set()
        assert _attendre(alice, a, "bloque")["erreur_code"] == "job.progress.timeout"
        assert _attendre(alice, b, "termine")["result"]["name"] == "b.md"
        assert (installation / "traitements" / a / "source" / "a.wav").read_bytes() == b"a"


def test_redemarrage_separe_les_depots_des_traitements_interrompus(installation) -> None:
    with resources.heavy(label="test"):
        with TestClient(api_main.app) as alice:
            _session(alice, "alice")
            a, b = _deposer(alice, "a"), _deposer(alice, "b")
            # Un processus disparu a laissé sa prise SQLite, sans arrêter la file proprement.
            file = api_main.app.state.file_service.base
            prise = file.prendre()
            assert prise is not None and prise.depot.id == a
            file.actualiser(prise, Suivi(etape="locuteurs", finies=["transcription"]), avance=True)

        with TestClient(api_main.app) as alice:
            _session(alice, "alice")
            reprise = _attendre(alice, a, "a_reprendre")
            assert reprise["etapes_faites"] == ["transcription"]
            assert reprise["etape_arret"] == "locuteurs"
            assert _attendre(alice, b, "en_attente")["position"] == 1
            assert alice.post(f"/api/jobs/{a}/restart").status_code == 200
            assert _attendre(alice, a, "en_attente")["position"] == 1
            assert _attendre(alice, b, "en_attente")["position"] == 2


def test_une_cle_de_requete_ne_reste_dans_aucun_fichier(installation, monkeypatch) -> None:
    cle = secrets.token_urlsafe(30)
    empreinte = hashlib.sha256(cle.encode()).hexdigest()
    lancer = file_processus.subprocess.Popen
    code = """
import hashlib
import sys
from pathlib import Path
from api import auth, traitement_calcul, traitement_enfant
from core import library, messages

empreinte_attendue = sys.argv.pop()
racine = Path(sys.argv[1]).parent
auth.DB_PATH = racine / 'auth.db'
library.OUTPUT_DIR = racine / 'output'

def transcrire(depot, source, destination, cle, progres, publier, reprise):
    assert hashlib.sha256(cle.encode()).hexdigest() == empreinte_attendue
    progres(0.5, messages.Message('step.audio.prepare', 'Diagnostic ' + cle, details=[{'echo': cle}]))
    if source.stem == 'refus':
        raise RuntimeError(messages.Message('test.refus', 'Refus ' + cle, details=[{'echo': cle}]))
    return {'name': 'reunion.md', 'content': 'Transcription synthétique.'}

traitement_calcul.transcrire = transcrire
traitement_enfant.main()
"""

    def lancer_enfant(args, **options):
        if args[1:3] == ["-m", "api.traitement_enfant"]:
            args = [sys.executable, "-c", code, *args[3:], empreinte]
        return lancer(args, **options)

    monkeypatch.setattr(file_processus.subprocess, "Popen", lancer_enfant)
    base = installation / "file.sqlite"
    wal = installation / "file.sqlite-wal"
    with TestClient(api_main.app) as alice, closing(sqlite3.connect(base)) as lecture:
        _session(alice, "alice")
        # Un lecteur conserve le WAL et ses écritures intermédiaires pour le contrôle.
        lecture.execute("BEGIN")
        lecture.execute("SELECT id FROM traitements").fetchall()
        for nom, etat in (("succes", "termine"), ("refus", "echec")):
            reponse = alice.post("/api/transcribe", data={"mistral_api_key": cle},
                                 files={"file": (f"{nom}.wav", nom.encode())})
            assert reponse.status_code == 200
            identifiant = reponse.json()["job_id"]
            vue = _attendre(alice, identifiant, etat)
            if etat == "echec":
                assert vue["erreur"] == "Refus [masqué]"
                assert vue["erreur_params"] == {"details": [{"echo": "[masqué]"}]}
            else:
                assert vue["result"]["content"] == "Transcription synthétique."
            dossier = installation / "traitements" / identifiant
            for fichier in (base, wal, *(p for p in dossier.rglob("*") if p.is_file())):
                contient_la_cle = cle.encode() in fichier.read_bytes()
                assert not contient_la_cle, f"Clé persistée dans {fichier.name}"
            assert api_main.app.state.file_service._cles == {}


def test_la_cle_est_retiree_avec_le_depot_et_la_relance_demande_une_cle(installation) -> None:
    cle = secrets.token_urlsafe(30)
    nouvelle = secrets.token_urlsafe(30)
    with resources.heavy(label="test"), TestClient(api_main.app) as alice:
        _session(alice, "alice")
        reponse = alice.post("/api/transcribe", data={"mistral_api_key": cle},
                             files={"file": ("depot.wav", b"audio")})
        assert reponse.status_code == 200
        identifiant = reponse.json()["job_id"]
        service = api_main.app.state.file_service
        premier = service.base.lire(identifiant, auth.utilisateur_actif("alice").id)
        assert premier is not None
        assert identifiant in service._cles
        assert alice.post(f"/api/jobs/{identifiant}/cancel").status_code == 200
        assert identifiant not in service._cles
        sans_cle = alice.post(f"/api/jobs/{identifiant}/restart")
        assert sans_cle.status_code == 409 and sans_cle.json()["code"] == "job.credentials.required"
        assert alice.post(f"/api/jobs/{identifiant}/restart", json={"mistral_api_key": nouvelle}).status_code == 200
        assert service._cles[identifiant] == nouvelle

        # Arrêt entre la prise et le lancement du calcul, avant que l’enfant reçoive la clé.
        assert service.base.prendre() is not None
        service.base.constater_interruption()
        assert alice.post(f"/api/jobs/{identifiant}/abandon").status_code == 200
        assert identifiant not in service._cles
        assert alice.delete(f"/api/jobs/{identifiant}/file").status_code == 200
        assert identifiant not in service._cles

        # SQLite peut réutiliser le rang du dernier dépôt. Une demande qui
        # avait déjà lu ce dépôt ne doit pas agir sur le suivant.
        bruno = TestClient(api_main.app)
        _session(bruno, "bruno")
        reponse = bruno.post("/api/transcribe", data={"mistral_api_key": cle},
                             files={"file": ("autre.wav", b"autre audio")})
        assert reponse.status_code == 200
        autre = service.base.lire(reponse.json()["job_id"], auth.utilisateur_actif("bruno").id)
        assert autre is not None and autre.ordre == premier.ordre
        assert not service.annuler(premier)
        assert _attendre(bruno, autre.depot.id, "en_attente")
        assert autre.depot.id in service._cles


@pytest.mark.parametrize("capture", [False, True])
def test_repli_402_file_apres_redemarrage(installation, monkeypatch, capture) -> None:
    monkeypatch.setattr(services_compte.config, "MISTRAL_API_KEY", "cle-fictive-du-serveur")
    lancer = file_processus.subprocess.Popen
    code = r"""
import json
import os
import sys
from pathlib import Path

from api import auth, services_compte, traitement_calcul, traitement_enfant
from core import library
from core.stt_mistral import _refus_lisible

racine = Path(sys.argv[1]).parent
auth.DB_PATH = racine / "auth.db"
library.OUTPUT_DIR = racine / "output"
services_compte.config.MISTRAL_API_KEY = "cle-fictive-du-serveur"

def calculer(source, *, engine_name, language, diarize_on, capture, output_dir, **_options):
    journal = racine / "moteurs.jsonl"
    with journal.open("a", encoding="utf-8") as sortie:
        sortie.write(json.dumps([engine_name, language, diarize_on, capture, source.read_text()]) + "\n")
    if engine_name == "mistral":
        raise _refus_lisible(402, "allocation épuisée")
    if len(journal.read_text().splitlines()) == 2:
        os._exit(17)  # interruption du premier Whisper, après le choix durable
    return output_dir / "transcript.md", "Texte synthétique."

traitement_calcul.pipeline.run = calculer
traitement_calcul.resultat_transcription = lambda _depot, sortie, contenu, _publier: {
    "name": sortie.name, "content": contenu,
}
traitement_enfant.main()
"""

    def lancer_enfant(args, **options):
        if args[1:3] == ["-m", "api.traitement_enfant"]:
            args = [sys.executable, "-c", code, *args[3:]]
        return lancer(args, **options)

    monkeypatch.setattr(file_processus.subprocess, "Popen", lancer_enfant)
    provenance = {"capture_application": "zoom.us", "capture_mode": "visio", "capture_id": str(uuid.uuid4())} if capture else {}
    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        assert alice.patch("/api/compte/services", json={"transcription": "mistral"}).status_code == 200
        envoyeur = alice
        if capture:
            secret = alice.post("/api/jetons", json={"nom": "Mac de test"}).json()["secret"]
            envoyeur = TestClient(api_main.app, headers={"Authorization": f"Bearer {secret}"})
        reponse = envoyeur.post("/api/transcribe", files={"file": ("reunion.wav", b"son fictif")},
                                data={"language": "fr", "mistral_api_key": "cle-fictive-du-depot", **provenance})
        assert reponse.status_code == 200, reponse.text
        identifiant = reponse.json()["job_id"]
        interruption = _attendre(alice, identifiant, "a_reprendre")
        assert not interruption.get("repli_mistral")
        assert interruption["cle_requise"] is False

    with TestClient(api_main.app) as alice:
        _session(alice, "alice")
        assert alice.post(f"/api/jobs/{identifiant}/restart").status_code == 200
        termine = _attendre(alice, identifiant, "termine")
        assert termine["result"]["content"] == "Texte synthétique."
        assert termine["repli_mistral"] is True
        [ligne] = alice.get("/api/jobs").json()["traitements"]
        assert ligne["id"] == identifiant
        assert ligne["repli_mistral"] is True
        assert alice.get("/api/compte/services").json()["transcription"] == "mistral"
        if capture:
            compagnon = TestClient(api_main.app, headers={"Authorization": f"Bearer {secret}"})
            etat = compagnon.get(f"/api/jobs/{identifiant}").json()
            assert etat["repli_mistral"] is True
            assert etat["result"] == {"name": "transcript.md"}

    appels = [json.loads(ligne) for ligne in (installation / "moteurs.jsonl").read_text().splitlines()]
    assert [appel[0] for appel in appels] == ["mistral", "whisper", "whisper"]
    provenance_attendue = {"application": "zoom.us", "mode": "visio", "capture_id": provenance["capture_id"]} if capture else None
    assert all(appel[1:] == ["fr", True, provenance_attendue, "son fictif"] for appel in appels)
