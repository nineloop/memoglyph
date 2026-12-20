"""Sigles AMI à tirets bas dans le garde de contenance partagé."""
from __future__ import annotations

import pytest

from core.experimental import guard

pytestmark = pytest.mark.unit

# ---------- Sigles à tirets bas ----------

# ES2002d, 00:09:43 : l'unité garde la graphie AMI.
UNITE_LCD = "you could take away the L_C_D_ panel and the advanced chip together"


@pytest.mark.parametrize("phrase, appui", [
    ("Removing the LCD panel and the advanced chip together could reduce costs.", UNITE_LCD),
    # dans l'autre sens : la phrase garde la graphie AMI, l'unité écrit le sigle
    ("Removing the L_C_D_ panel could reduce costs.", "you could take away the LCD panel"),
    # tiret bas final facultatif
    ("Removing the LCD panel could reduce costs.", "you could take away the L_C_D panel"),
])
def test_un_sigle_a_tirets_bas_vaut_le_sigle_ecrit_d_un_mot(phrase, appui) -> None:
    assert guard.check_sentence(phrase, appui)["ok"]


def test_un_chiffre_invente_reste_refuse() -> None:
    verdict = guard.check_sentence("Removing the LCD panel saves 12 euros.", UNITE_LCD)
    assert not verdict["ok"] and verdict["missing_numbers"] == ["12"]


def test_une_entite_inventee_reste_refusee() -> None:
    verdict = guard.check_sentence("Removing the LCD panel pleases Philips.", UNITE_LCD)
    assert not verdict["ok"] and verdict["missing_entities"] == ["Philips"]


def test_rien_d_autre_n_est_assoupli() -> None:
    # Un sigle absent de l'unité, sous l'une ou l'autre graphie, reste refusé.
    assert guard.check_sentence("Removing the DVD panel helps.", UNITE_LCD)["missing_entities"] == ["DVD"]
    assert not guard.check_sentence("Removing the D_V_D_ panel helps.", UNITE_LCD)["ok"]
    # « V_CR_ » n'est pas une suite de lettres isolées : il n'est pas lu « VCR ».
    assert guard.check_sentence("The remote skips the VCR.", "not the V_CR_")["missing_entities"] == ["VCR"]
    # Un sigle n'est pas confondu avec un autre mot qui contient ses lettres.
    assert not guard.check_sentence("Removing the LCDX panel helps.", UNITE_LCD)["ok"]
