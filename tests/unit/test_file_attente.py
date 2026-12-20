from __future__ import annotations

import hashlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from api import auth, services_compte, traitement_calcul
from api.file_attente import Depot, FileAttente, OptionsCompteRendu, OptionsTranscription, ReunionExistante, Suivi
from core import projects


def _transcription(numero: int, *, compte: str = "alice", reunion: ReunionExistante | None = None) -> Depot:
    return Depot(
        id=f"{numero:012x}", compte_id=compte, titre=f"Réunion {numero}",
        empreinte=hashlib.sha256(str(numero).encode()).hexdigest(),
        plan=["transcription", "locuteurs"], reunion_existante=reunion,
        options=OptionsTranscription(fichier=f"{numero}.wav", moteur="whisper", fournisseur="mlx",
                                     diariser=True, profiler=False, horodatages=True,
                                     sensibilite="standard"),
    )


def _rapport(numero: int) -> Depot:
    return Depot(
        id=f"{numero:012x}", compte_id="alice", titre=f"Compte rendu {numero}",
        plan=["extraction", "organisation", "redaction"],
        options=OptionsCompteRendu(document_id="X", nom_transcript="reunion.md", fournisseur="mlx"),
    )


@pytest.mark.parametrize(("moteur", "implicite", "retenu", "autorise", "attendu"), [
    ("mistral", True, "mistral", True, "mistral"),
    ("mistral", True, "mistral", False, "cohere"),
    ("mistral", True, "whisper", True, "whisper"),
    ("whisper", True, "mistral", True, "whisper"),
    ("mistral", False, "whisper", False, "mistral"),
])
def test_la_file_recontrole_un_envoi_implicite_sans_promouvoir_une_transcription_locale(
    tmp_path, monkeypatch, moteur, implicite, retenu, autorise, attendu,
) -> None:
    dossier = tmp_path / "Destination"
    projects.create(dossier, name="Destination", owner="proprietaire")
    monkeypatch.setattr(services_compte.config, "MISTRAL_API_KEY", "cle-de-test")
    monkeypatch.setattr(auth, "services_du_compte", lambda _id: {"transcription": retenu})
    proprietaires = []

    def autorisation(identifiant):
        proprietaires.append(identifiant)
        return autorise

    monkeypatch.setattr(services_compte.sensitivity, "autorise", autorisation)
    depot = _transcription(1)
    donnees = depot.model_dump()
    donnees["options"].update(moteur=moteur, sensibilite="ultra_confidential")
    if implicite:  # Sans le champ, le format historique reste celui d'un moteur explicite.
        donnees["options"]["moteur_implicite"] = True
    else:
        donnees["options"].pop("moteur_implicite")
    depot_relu = Depot.model_validate(donnees)
    options = traitement_calcul.options_pipeline(depot_relu, dossier, None, lambda _event: None)

    assert options["engine_name"] == attendu
    assert proprietaires == (["proprietaire"] if implicite and moteur == retenu == "mistral" else [])


def test_un_seul_creneau_priorite_puis_ordre_depot(tmp_path: Path) -> None:
    file = FileAttente(tmp_path / "file.sqlite")
    transcription = file.deposer(_transcription(1))
    premier_cr = file.deposer(_rapport(2))
    second_cr = file.deposer(_rapport(3))

    assert file.devant(transcription) == 2
    with ThreadPoolExecutor(max_workers=2) as pool:
        prises = list(pool.map(lambda _numero: file.prendre(), range(2)))
    assert [prise.depot.id for prise in prises if prise is not None] == [premier_cr.depot.id]

    en_cours = file.cours()
    assert en_cours is not None
    file.achever(en_cours, "termine", Suivi())
    suivant = file.prendre()
    assert suivant is not None and suivant.depot.id == second_cr.depot.id


def test_annule_en_attente_et_garde_le_fichier_pour_relancer(tmp_path: Path) -> None:
    file = FileAttente(tmp_path / "file.sqlite")
    file.deposer(_transcription(1))
    attente = file.deposer(_transcription(2))
    source = file.racine / attente.depot.id / "2.wav"
    source.parent.mkdir()
    source.write_bytes(b"son")
    premier = file.prendre()
    assert premier is not None and not file.annuler(premier)

    assert file.annuler(attente)
    assert file.lire(attente.depot.id, "bruno") is None
    annule = file.lire(attente.depot.id, "alice")
    assert annule is not None and annule.etat == "annule"
    assert source.read_bytes() == b"son"

    assert file.relancer(annule)
    assert source.read_bytes() == b"son"
    file.achever(premier, "termine", Suivi())
    repris = file.prendre()
    assert repris is not None and repris.depot == attente.depot


def test_redemarrage_preserve_la_place_et_demande_la_relance(tmp_path: Path) -> None:
    base = tmp_path / "file.sqlite"
    file = FileAttente(base)
    file.deposer(_transcription(1))
    attente = file.deposer(_transcription(2))
    en_cours = file.prendre()
    assert en_cours is not None
    suivi = Suivi(progression=0.5, etape="locuteurs", finies=["transcription"])
    file.actualiser(en_cours, suivi, avance=True)

    redemarree = FileAttente(base)
    redemarree.constater_interruption()
    interruption = redemarree.lire(en_cours.depot.id, "alice")
    assert interruption is not None and interruption.etat == "a_reprendre"
    assert interruption.suivi == suivi
    assert redemarree.lire(attente.depot.id, "alice") == attente

    assert redemarree.relancer(interruption)
    reprise = redemarree.prendre()
    assert reprise is not None and reprise.depot.id == interruption.depot.id
    assert reprise.suivi.finies == ["transcription"]


def test_le_doublon_et_l_attente_de_six_heures_ne_prennent_pas_le_creneau(tmp_path: Path) -> None:
    maintenant = [1000.0]
    file = FileAttente(tmp_path / "file.sqlite", horloge=lambda: maintenant[0])
    retenu = file.deposer(_transcription(1, reunion=ReunionExistante(name="reunion.md", project_id="p", titre="R")))
    premier = file.deposer(_transcription(2))
    second = file.deposer(_transcription(3, compte="bruno"))
    pris = file.prendre()
    assert pris is not None and pris.depot.id == premier.depot.id

    maintenant[0] += 6 * 3600
    file.achever(pris, "echec", Suivi(erreur="plafond atteint", erreur_code="cr.sortie.tronquee"))
    echec = file.lire(premier.depot.id, "alice")
    assert echec is not None and echec.suivi.erreur_code == "cr.sortie.tronquee"
    assert file.lire(retenu.depot.id, "alice") == retenu
    suivant = file.prendre()
    assert suivant is not None and suivant.depot.id == second.depot.id
    assert file.lire(second.depot.id, "alice") is None
