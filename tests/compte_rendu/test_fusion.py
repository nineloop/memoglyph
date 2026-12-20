"""A2.9 : invite compacte. fusion_s=0 ne change rien ; la fusion respecte le locuteur et la fenêtre ; les lignes du
contrôle restent la transcription entière."""
from core.compte_rendu.transcription import analyser_transcription, texte_pour_modele

AVEC = """**Speaker 1** [00:00:01] Bonjour à tous.
**Speaker 1** [00:00:05] On commence.
**Speaker 2** [00:00:07] D'accord.
**Speaker 1** [00:00:09] Premier point.
**Speaker 1** [00:00:20] Suite du point.
**Speaker 1** [00:00:25] Fin.
"""
SANS = "[00:00:01] a\n[00:00:10] b\n[00:00:17] c\n"


def test_zero_ne_change_rien():
    _, lignes = analyser_transcription(AVEC)
    assert texte_pour_modele(lignes, 0) == texte_pour_modele(lignes)
    assert texte_pour_modele(lignes).count("\n") == 5


def test_fusion_par_locuteur_et_fenetre():
    _, lignes = analyser_transcription(AVEC)
    assert texte_pour_modele(lignes, 15).splitlines() == [
        "[00:00:01] S1 : Bonjour à tous. On commence.",
        "[00:00:07] S2 : D'accord.",
        "[00:00:09] S1 : Premier point. Suite du point.",   # 00:00:20 est à 11 s de 00:00:09
        "[00:00:25] S1 : Fin.",                             # 00:00:25 est à 16 s : nouveau groupe
    ]
    assert len(lignes) == 6                         # le contrôle garde toutes les lignes


def test_sans_locuteurs():
    _, lignes = analyser_transcription(SANS)
    assert texte_pour_modele(lignes, 15).splitlines() == ["[00:00:01] a b", "[00:00:17] c"]


# R3 recale l’heure du groupe compact sur celle de la ligne citée.
GROUPE = """**Speaker 1** [00:16:56] Le format, c'est une question assez vaste.
**Speaker 1** [00:17:09] Où est-ce qu'on dépose les brouillons validés ?
**Speaker 2** [00:17:30] Bonne question.
"""


def _cr_q(h, texte):
    return {"resume": "r", "sujets": [], "jalons": [], "decisions": [], "engagements": [], "risques": [],
            "questions_ouvertes": [{"texte": texte, "horodatage": h}]}


def test_groupes_fusion_indices():
    from core.compte_rendu.transcription import groupes_fusion
    _, lignes = analyser_transcription(AVEC)
    assert groupes_fusion(lignes, 15) == [[0, 1], [2], [3, 4], [5]]


def test_r3_heure_de_la_ligne_d_origine():
    from core import compte_rendu as cr
    from core.compte_rendu.heures import compter_reparations, reparer_heures
    g = cr.charger_gabarit("projet")
    _, lignes = analyser_transcription(GROUPE)
    c = _cr_q("00:16:56", "Où dépose-t-on les brouillons validés ?")
    faites = reparer_heures(c, g, lignes, fusion_s=15)
    assert [(f["regle"], f["avant"], f["apres"]) for f in faites] == [("R3 début de groupe", "00:16:56", "00:17:09")]
    assert c["questions_ouvertes"][0]["heure_origine"] == "00:16:56"
    assert compter_reparations(faites)["R3 début de groupe"] == 1


def test_r3_garde_la_premiere_ligne_et_ne_joue_pas_sans_fusion():
    from core import compte_rendu as cr
    from core.compte_rendu.heures import compter_reparations, reparer_heures
    g = cr.charger_gabarit("projet")
    _, lignes = analyser_transcription(GROUPE)
    c = _cr_q("00:16:56", "Le format est une question assez vaste.")
    assert reparer_heures(c, g, lignes, fusion_s=15) == []     # les mots sont sur la première ligne : rien ne bouge
    c = _cr_q("00:16:56", "Où dépose-t-on les brouillons validés ?")
    assert reparer_heures(c, g, lignes) == []                    # ligne à ligne : R3 inactif
    assert "R3 début de groupe" not in compter_reparations([])
