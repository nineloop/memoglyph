"""Gabarits avec locuteurs : la consigne décrit les lignes que la chaîne envoie au modèle.

Une transcription avec locuteurs part au modèle sous la forme `[hh:mm:ss] S2 : texte` (`texte_pour_modele`).
Chaque gabarit le dit, et ne dit plus que la transcription « ne distingue pas les personnes ».
Seule la consigne change : rubriques, `id` et schéma restent ceux des versions précédentes."""
import pytest

from core import compte_rendu as cr
from core.compte_rendu.transcription import Ligne, texte_pour_modele

DOSSIER = cr.contrat.DOSSIER_GABARITS
TOUS = sorted(p.stem for p in DOSSIER.glob("*.yaml"))


@pytest.mark.parametrize("nom", TOUS)
def test_la_consigne_decrit_les_lignes_etiquetees(nom):
    c = cr.consigne(cr.charger_gabarit(nom))
    assert "ne distingue pas les personnes" not in c
    assert "au format [hh:mm:ss] S1 : texte ;" in c
    assert "chaque ligne porte l'étiquette de son locuteur (S1, S2…), qui n'est pas un prénom" in c


def test_le_format_annonce_est_celui_que_recoit_le_modele():
    lignes = [Ligne(1, "00:00:01", "On commence.", "Speaker 1"), Ligne(9, "00:00:09", "D'accord.", "Speaker 2")]
    assert texte_pour_modele(lignes).splitlines() == ["[00:00:01] S1 : On commence.", "[00:00:09] S2 : D'accord."]


def test_projet_fait_ecrire_l_etiquette_de_qui_s_engage():
    q = next(r for r in cr.charger_gabarit("projet").rubriques if r.id == "engagements").question
    assert "écris son étiquette dans qui" in q
    assert "non nommé" not in q
    assert "n'invente pas de prénom" in q
