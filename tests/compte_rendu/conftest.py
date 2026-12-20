"""Fixtures synthétiques du compte rendu."""

import pytest


@pytest.fixture
def transcription(tmp_path):
    chemin = tmp_path / "reunion.md"
    chemin.write_text("---\nid: essai\ntitle: Essai\ndate: 2026-12-05\n---\n"
                      "[00:00:01] Bonjour, on parle du budget de la plateforme.\n"
                      "[00:00:09] Paul, tu peux envoyer le devis vendredi ?\n"
                      "[00:00:14] Oui, je le fais.\n", encoding="utf-8")
    return chemin


@pytest.fixture
def projet_yaml(tmp_path):
    chemin = tmp_path / "projet.yaml"
    chemin.write_text("id: exemple\ngabarit: projet\nlangue: fr\n"
                      "modeles: {defaut: 'local:q27', max_sortie: 8000}\n", encoding="utf-8")
    return chemin
