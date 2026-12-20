"""Recalage déterministe des heures citées."""
import json

from core import compte_rendu as cr
from core.compte_rendu.chaine import Preparation, relire
from core.compte_rendu.heures import reparer_heures
from core.compte_rendu.transcription import analyser_transcription

# 1 h 10 de réunion, avec des lignes porteuses à 00:46:31 et à 01:08:22, et une ligne sans rapport près de 00:08:22.
TRANSCRIPT = "\n".join([
    "[00:00:05] Bonjour, on commence la revue du projet.",
    "[00:08:20] On regarde ensemble les chiffres du trimestre écoulé.",
    "[00:46:31] On valide le budget du prototype pour janvier.",
    "[00:50:00] Passons au point suivant sur les fournisseurs.",
    "[01:08:22] Karim enverra le planning détaillé des livraisons vendredi.",
    "[01:10:00] Merci à tous, fin de la réunion.",
])


def _cr(dec_h, eng_h):
    return {"resume": "Revue du projet.", "sujets": [], "jalons": [], "questions_ouvertes": [], "risques": [],
            "decisions": [{"texte": "Le budget du prototype est validé pour janvier.", "horodatage": dec_h}],
            "engagements": [{"qui": "Karim", "quoi": "Envoyer le planning détaillé des livraisons vendredi.",
                             "horodatage": eng_h}]}


def _lignes():
    return analyser_transcription(TRANSCRIPT)[1]


def test_r2_mmss00_puis_r1_heure_perdue():
    g = cr.charger_gabarit("projet")
    c = _cr("46:31:00", "00:08:22")   # R2 : MM:SS:00 au-delà de la fin ; R1 : heure perdue (01 → 00)
    faites = reparer_heures(c, g, _lignes())
    assert [(f["regle"], f["avant"], f["apres"]) for f in faites] == [
        ("R2 MM:SS:00", "46:31:00", "00:46:31"), ("R1 heure perdue", "00:08:22", "01:08:22")]
    assert c["decisions"][0]["horodatage"] == "00:46:31" and c["decisions"][0]["heure_origine"] == "46:31:00"
    assert c["engagements"][0]["horodatage"] == "01:08:22" and c["engagements"][0]["heure_origine"] == "00:08:22"


def test_heures_justes_non_touchees():
    g = cr.charger_gabarit("projet")
    c = _cr("00:46:31", "01:08:22")
    avant = json.dumps(c, sort_keys=True)
    assert reparer_heures(c, g, _lignes()) == []
    assert json.dumps(c, sort_keys=True) == avant


def test_heure_en_00_dans_la_reunion_non_touchee_par_r2():
    """« 00:50:00 » finit par :00 mais tombe dans la réunion : ce n'est pas un MM:SS:00."""
    g = cr.charger_gabarit("projet")
    c = _cr("00:50:00", "01:08:22")
    assert all(f["regle"] != "R2 MM:SS:00" for f in reparer_heures(c, g, _lignes()))


def test_chaine_mesure_avant_apres_et_rendu_signale():
    g = cr.charger_gabarit("projet")
    meta, lignes = analyser_transcription(TRANSCRIPT)
    prep = Preparation(g, None, meta, lignes, "", "")
    res = relire(json.dumps(_cr("46:31:00", "00:08:22"), ensure_ascii=False), prep)
    m = res.mesure
    assert m["heures_reparees"] == {"total": 2, "R2 MM:SS:00": 1, "R1 heure perdue": 1}
    assert m["citations"]["juste"] > m["citations_avant_reparation"]["juste"]
    assert "_(heure réparée ; écrite 46:31:00)_" in res.markdown
    assert any(x.get("heure_origine") == "00:08:22" for x in res.index)
