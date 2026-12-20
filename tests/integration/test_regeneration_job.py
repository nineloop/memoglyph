"""Régénérer un compte rendu comme un traitement.

`POST /api/transcript/{name}/report/jobs` vérifie les conditions de rédaction avant de créer le traitement.
La chaîne de génération est la vraie (versions, front matter, indexation) ; seule l'étape qui appelle le
modèle est remplacée.
"""
from __future__ import annotations

import threading
import time

import pytest
import yaml
from fastapi.testclient import TestClient

from api import auth, file_processus, traitement_enfant
from api import main as api_main
from api.file_attente import FileAttente
from api.jobs import JobManager
from core import compte_rendu, config, docid, library, llm, projects, report, resources, sensitivity
from core.experimental import app_report
from tests.compte_rendu.donnees import reponse_structuree

pytestmark = [pytest.mark.integration, pytest.mark.sans_session]

MOT_DE_PASSE = "un mot de passe solide"


@pytest.fixture
def comptes(isolated_stores, tmp_path, monkeypatch):
    monkeypatch.setattr(auth, "DB_PATH", tmp_path / "auth.db")
    monkeypatch.setattr(auth, "CODE_PATH", tmp_path / ".memoglyph-installation")
    monkeypatch.setattr(api_main, "UPLOAD_DIR", tmp_path / "uploads")
    monkeypatch.setattr(api_main, "jobs", JobManager())
    auth.creer_compte("admin", MOT_DE_PASSE, admin=True)
    auth.creer_compte("alice", MOT_DE_PASSE)
    auth.creer_compte("bruno", MOT_DE_PASSE)
    return isolated_stores["output_dir"]


def connecte(identifiant: str) -> TestClient:
    client = TestClient(api_main.app)
    assert client.post("/api/auth/connexion", json={
        "identifiant": identifiant, "mot_de_passe": MOT_DE_PASSE}).status_code == 200
    return client


class Modele:
    """Fige le genre, peut suspendre le traitement pendant sa préparation et compte les générations."""

    def __init__(self) -> None:
        self.appels: list[dict] = []
        self.libere = threading.Event()
        self.libere.set()

    def classer(self, *_a, **_k):
        assert self.libere.wait(10), "modèle jamais libéré"
        return "projet"

    def __call__(self, _systeme, _transcript, *, provider, schema, **options):
        self.appels.append({"provider": provider})
        reponse = reponse_structuree(schema)
        assert reponse is not None
        return reponse


@pytest.fixture
def modele(comptes, monkeypatch) -> Modele:
    faux = Modele()
    monkeypatch.setattr(llm, "chat_json", faux)
    monkeypatch.setattr(report, "classify_genre", faux.classer)
    monkeypatch.setattr(app_report.semantic, "index_name", lambda name: 0)
    return faux


def reunion(sortie, proprietaire: str, nom: str = "reunion.md", sensibilite: str | None = None,
            corps: str = "[00:00:01] Bonjour à tous.\n\n[00:00:04] On fixe le prix.") -> str:
    dossier, projet = projects.personal_inbox(sortie, proprietaire)
    meta = {"id": docid.nouveau(), "meeting_id": docid.nouveau(), "project_id": projet.id, "title": "Point prix"}
    if sensibilite:
        meta["sensitivity"] = sensibilite
    (dossier / nom).write_text(f"---\n{yaml.safe_dump(meta, allow_unicode=True)}---\n\n## Transcript\n\n{corps}\n",
                               encoding="utf-8")
    library.reindex()
    return nom


def lancer(client: TestClient, nom: str, **corps):
    return client.post(f"/api/transcript/{nom}/report/jobs", params={"view_scope": "all"},
                       json={"llm_provider": "mlx", **corps})


def attendre(client: TestClient, job_id: str) -> dict:
    for _ in range(1000):
        etat = client.get(f"/api/jobs/{job_id}").json()
        if etat["status"] in {"done", "error"}:
            return etat
        time.sleep(0.005)
    raise AssertionError("traitement sans fin")


def resultat_compte_rendu(client: TestClient, reponse) -> dict:
    assert reponse.status_code == 200, reponse.text
    etat = attendre(client, reponse.json()["job_id"])
    assert etat["status"] == "done", etat
    return etat["result"]


def test_a_failed_report_leaves_a_durable_reserve_in_the_transcript(comptes, monkeypatch) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    corps = library.get_transcript(nom)["body"]

    def echec(*_args, **_kwargs):
        raise RuntimeError("Le service LLM (mlx) n'est pas disponible.\n  détail")

    monkeypatch.setattr(report, "generate_report", echec)
    assert attendre(alice, lancer(alice, nom).json()["job_id"])["status"] == "error"
    document = library.get_transcript(nom)
    assert document["body"] == corps
    assert document["meta"]["report_error"] == "Le service LLM (mlx) n'est pas disponible. détail"


# Le calcul de contexte reste borné et son code doit être gardé dans le transcript.
# Le cas synchrone et son statut HTTP disparaissent, le traitement reste soumis aux mêmes contrôles.
def test_contexte_depasse_apres_compactage_sur_le_traitement(comptes, modele, monkeypatch):
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    monkeypatch.setattr(config, "INKLING_NUM_CTX", 9_000)  # le compte rendu local écrit avec Inkling
    comptages = []

    def compter(*_args, **_kwargs):
        comptages.append(True)
        return 489

    monkeypatch.setattr(llm, "compter_invite_json", compter)
    reponse = lancer(alice, nom)
    assert reponse.status_code == 200, reponse.text
    etat = attendre(alice, reponse.json()["job_id"])
    assert etat["status"] == "error" and etat["error_code"] == "step.error.contextExceeded"
    assert library.get_transcript(nom)["meta"]["report_error"] == etat["error_code"]
    assert len(comptages) == 2 and modele.appels == []
    assert [f.name for f in comptes.rglob("*.md")] == [nom]


# Les sorties invalides et tronquées portent le même code dans l’état du traitement.
# Le code d’erreur du traitement remplace le 502 de la route retirée.
@pytest.mark.parametrize("erreur", [compte_rendu.SortieInvalide, compte_rendu.SortieTronquee])
def test_le_traitement_signale_une_sortie_inexploitable(comptes, monkeypatch, erreur):
    alice = connecte("alice")
    nom = reunion(comptes, "alice")

    def echec(*_args, **_kwargs):
        raise erreur("Diagnostic interne du modèle")

    monkeypatch.setattr(report, "generate_report", echec)
    reponse = lancer(alice, nom)
    assert reponse.status_code == 200, reponse.text
    etat = attendre(alice, reponse.json()["job_id"])
    assert etat["status"] == "error"
    assert etat["error_code"] == "step.error.malformedOutput"


# La réserve conserve le diagnostic d’une erreur de sortie encore produite.
# ExtractionVide est retirée, mais le mécanisme de réserve est toujours utilisé.
def test_une_sortie_invalide_inscrit_son_diagnostic_dans_la_reserve(comptes, monkeypatch) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")

    def echec(*_args, **_kwargs):
        raise compte_rendu.SortieInvalide("Structure invalide.\n Section manquante.")

    monkeypatch.setattr(report, "generate_report", echec)
    assert attendre(alice, lancer(alice, nom).json()["job_id"])["status"] == "error"
    assert library.get_transcript(nom)["meta"]["report_error"] == "Structure invalide. Section manquante."


def test_la_marque_de_compte_rendu_s_allume_puis_s_eteint(comptes, modele, monkeypatch, tmp_path) -> None:
    nom = reunion(comptes, "alice")
    generer = report.generate_report
    cause = "Cause " + "x" * 400

    def echec(*_args, **_kwargs):
        raise RuntimeError("Cause\n" + "x" * 400)

    def calculer(base, traitement, cle, _verrou, publier, _arret):
        try:
            traitement_enfant.executer(
                FileAttente(base), traitement, cle,
                lambda evenement: publier(file_processus.EvenementProcessus.model_validate(evenement)),
            )
        except RuntimeError as exc:
            return file_processus.IssueProcessus("echec", str(exc))
        return file_processus.IssueProcessus("termine")

    def marque(client):
        [ligne] = client.get("/api/meetings", params={"view_scope": "all"}).json()
        return ligne["report_error"]

    monkeypatch.setattr(file_processus, "executer", calculer)
    monkeypatch.setattr(api_main, "_startup_reindex", lambda: None)
    monkeypatch.setattr(api_main, "_startup_finops", lambda: None)
    monkeypatch.setenv("MEMOGLYPH_USAGE_DB", str(tmp_path / "usage.db"))
    with TestClient(api_main.app) as alice:
        assert alice.post("/api/auth/connexion", json={
            "identifiant": "alice", "mot_de_passe": MOT_DE_PASSE,
        }).status_code == 200
        assert marque(alice) is None
        monkeypatch.setattr(report, "generate_report", echec)
        assert attendre(alice, lancer(alice, nom).json()["job_id"])["status"] == "error"
        assert marque(alice) == cause[:300]
        monkeypatch.setattr(report, "generate_report", generer)
        assert attendre(alice, lancer(alice, nom).json()["job_id"])["status"] == "done"
        assert marque(alice) is None


def test_la_regeneration_est_un_traitement_de_nature_compte_rendu(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")

    reponse = lancer(alice, nom)

    assert reponse.status_code == 200 and set(reponse.json()) == {"job_id"}
    etat = attendre(alice, reponse.json()["job_id"])
    assert etat["status"] == "done"
    ligne = next(t for t in alice.get("/api/jobs").json()["traitements"] if t["id"] == reponse.json()["job_id"])
    assert ligne["nature"] == "compte-rendu"
    assert ligne["titre"] == "Point prix"                       # le titre de la réunion
    assert ligne["projet_nom"] and ligne["projet_id"]            # le projet de la réunion
    assert ligne["etapes"] == 3                                  # extraction, organisation, rédaction
    resultat = etat["result"]
    assert resultat["name"] != nom and resultat["meeting_id"] and resultat["project_id"]
    assert "content" not in resultat                             # le texte ne voyage pas dans le suivi


def test_une_nouvelle_version_s_ajoute_sans_ecraser_et_dit_son_modele(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")

    premier = attendre(alice, lancer(alice, nom).json()["job_id"])["result"]["name"]
    second = attendre(alice, lancer(alice, nom).json()["job_id"])["result"]["name"]

    assert premier != second
    dossier = next(iter(comptes.rglob(premier))).parent
    assert (dossier / premier).exists() and (dossier / second).exists()      # aucune version écrasée
    for version in (premier, second):
        meta, _ = library._split_frontmatter((dossier / version).read_text(encoding="utf-8"))
        assert meta["type"] == "report" and meta["source_transcript"] == nom
        assert meta["model"], "le modèle servi est écrit dans le front matter"
    # « mlx » choisi, le compte rendu est écrit par Inkling dans le processus.
    assert len(modele.appels) == 2 and modele.appels[0]["provider"] == "inkling"


def test_l_etape_avance_avec_les_codes_du_compte_rendu(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    modele.libere.clear()
    job = lancer(alice, nom).json()["job_id"]

    for _ in range(1000):
        etat = alice.get(f"/api/jobs/{job}").json()
        if etat["message_code"] == "step.report.extract":
            break
        time.sleep(0.005)
    assert etat["etape"] == 1 and etat["etapes"] == 3 and etat["status"] == "running"
    modele.libere.set()
    assert attendre(alice, job)["status"] == "done"


# Vérifier que seul le dépôt de traitement reste enregistré dans le contrat HTTP.
# La garde du succès de la route synchrone devient une vérification de son retrait.
def test_la_route_synchrone_n_est_plus_exposee(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")

    reponse = alice.post(f"/api/transcript/{nom}/report", params={"view_scope": "all"}, json={"llm_provider": "mlx"})

    assert reponse.status_code == 404
    assert alice.get("/api/jobs").json()["traitements"] == []
    assert modele.appels == []


def test_une_reunion_confidentielle_refuse_un_fournisseur_en_ligne_sans_rien_creer(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice", sensibilite="ultra_confidential")

    reponse = lancer(alice, nom, llm_provider="mistral")

    assert reponse.status_code == 403 and reponse.json()["detail"] == sensitivity.REFUS_CLOUD
    assert alice.get("/api/jobs").json()["traitements"] == [] and modele.appels == []
    # En local, la même réunion se régénère.
    assert attendre(alice, lancer(alice, nom).json()["job_id"])["status"] == "done"


def test_les_refus_avant_le_traitement(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    sans_heure = reunion(comptes, "alice", nom="sans-heure.md", corps="Bonjour à tous. On fixe le prix.")

    assert lancer(alice, nom, llm_provider="inconnu").status_code in (400, 422)   # fournisseur invalide
    assert lancer(alice, sans_heure).status_code == 400                           # transcript non citable
    assert alice.post("/api/transcript/absent.md/report/jobs", params={"view_scope": "all"},
                      json={"llm_provider": "mlx"}).status_code == 404
    assert alice.get("/api/jobs").json()["traitements"] == [] and modele.appels == []


def test_un_autre_compte_a_un_404_et_rien_ne_part(comptes, modele) -> None:
    alice, bruno = connecte("alice"), connecte("bruno")
    nom = reunion(comptes, "alice")

    reponse = lancer(bruno, nom)

    assert reponse.status_code == 404
    assert alice.get("/api/jobs").json()["traitements"] == [] and modele.appels == []
    # Le suivi d'Alice reste à Alice.
    job = lancer(alice, nom).json()["job_id"]
    assert bruno.get(f"/api/jobs/{job}").status_code == 404
    assert bruno.get("/api/jobs").json()["traitements"] == []
    attendre(alice, job)


def test_trop_de_traitements_donne_un_429_et_n_enregistre_rien(comptes, modele, monkeypatch) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    monkeypatch.setattr(api_main, "jobs", JobManager(max_active=1))
    modele.libere.clear()
    premier = lancer(alice, nom).json()["job_id"]

    refuse = lancer(alice, nom)

    assert refuse.status_code == 429
    assert len(alice.get("/api/jobs").json()["traitements"]) == 1
    modele.libere.set()
    attendre(alice, premier)
    assert len(modele.appels) == 1


def test_le_traitement_attend_son_tour_et_le_dit(comptes, modele, monkeypatch) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    pris, fin = threading.Event(), threading.Event()

    def occuper() -> None:
        with resources.heavy(label="autre travail"):
            pris.set()
            fin.wait(10)

    fil = threading.Thread(target=occuper)
    fil.start()
    assert pris.wait(5)
    job = lancer(alice, nom).json()["job_id"]
    for _ in range(1000):
        ligne = next(t for t in alice.get("/api/jobs").json()["traitements"] if t["id"] == job)
        if ligne["en_attente"]:
            break
        time.sleep(0.005)
    assert ligne["en_attente"] is True and modele.appels == []
    fin.set()
    fil.join(5)
    assert attendre(alice, job)["status"] == "done"
    assert len(modele.appels) == 1


def test_la_cle_en_ligne_ne_figure_dans_aucun_suivi(comptes, modele) -> None:
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    cle = "cle-secrete-de-test-0123456789"

    job = lancer(alice, nom, mistral_api_key=cle).json()["job_id"]
    etat = attendre(alice, job)

    assert cle not in alice.get(f"/api/jobs/{job}").text
    assert cle not in alice.get("/api/jobs").text
    assert cle not in str(etat)


def test_une_regeneration_en_attente_annulee_n_ecrit_aucun_compte_rendu(comptes, modele) -> None:
    """La régénération passe par le MÊME assistant de créneau que la transcription."""
    from tests.integration.test_annulation_job import creneau_tenu, _fils_de_traitement
    alice = connecte("alice")
    nom = reunion(comptes, "alice")
    avant_fichiers = sorted(p.name for p in comptes.rglob("*.md"))
    fils_avant = {id(t) for t in _fils_de_traitement()}
    try:
        with creneau_tenu():
            job = lancer(alice, nom).json()["job_id"]
            for _ in range(1000):
                if alice.get(f"/api/jobs/{job}").json()["en_attente"]:
                    break
                time.sleep(0.005)
            assert alice.get(f"/api/jobs/{job}").json()["en_attente"] is True, "ancre : il attend sa place"

            reponse = alice.post(f"/api/jobs/{job}/cancel")

            assert reponse.status_code == 200 and reponse.json()["statut"] == "annule"
    finally:                                   # le créneau est libéré ; on attend la fin du fil, quoi qu'il arrive
        for fil in _fils_de_traitement():
            if id(fil) not in fils_avant:
                fil.join(15)
    assert modele.appels == [], "le modèle n'a pas été appelé"
    assert sorted(p.name for p in comptes.rglob("*.md")) == avant_fichiers, "aucun compte rendu écrit"
    etat = alice.get(f"/api/jobs/{job}").json()
    assert etat["status"] == "error" and etat["error_code"] == "step.error.cancelled"
    # Ancre : sans annulation, la même chaîne appelle bien le modèle une fois.
    second = lancer(alice, nom).json()["job_id"]
    assert attendre(alice, second)["status"] == "done" and len(modele.appels) == 1
