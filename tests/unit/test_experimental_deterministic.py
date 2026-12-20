"""Étapes DÉTERMINISTES du pipeline expérimental — sans LLM.

Couvre le découpage borné, la validation timestamp/dédup, le veto d'exclusion et
le garde de contenance. Ces briques portent les garanties d'intégrité.
"""
from __future__ import annotations

from core.experimental import guard
from core.experimental.chunking import token_chunks, est_tokens, profile_themes


# ---------- découpage borné en tokens ----------
def test_token_chunks_respecte_la_borne_et_les_frontieres():
    lines = [f"**Speaker 1** [00:0{i}:00] réplique numéro {i} avec du texte" for i in range(9)]
    chunks = token_chunks(lines, bound_tokens=80, overhead_tokens=20)
    assert len(chunks) >= 2  # doit couper
    for c in chunks:
        assert est_tokens(c) <= 80  # jamais au-dessus de la borne
    # aucune réplique perdue ni coupée
    assert sum(len(c.splitlines()) for c in chunks) == len(lines)


def test_profile_themes_lit_le_bloc_existant():
    body = "## Transcript\n**Thèmes :** Alpha · Beta · Gamma\n"
    assert profile_themes(body) == ["Alpha", "Beta", "Gamma"]
    assert profile_themes("aucun bloc") == []


# ---------- validation timestamp/support + dédup ----------
# ---------- garde de contenance / provenance ----------
def test_guard_rejette_nombre_et_entite_absents():
    support = "L'equipe gagne en 2018 face a l'Espagne."
    ok = guard.check_sentence("Victoire en 2018 contre l'Espagne.", support)
    assert ok["ok"]
    bad_num = guard.check_sentence("Victoire en 98 contre l'Espagne.", support)
    assert not bad_num["ok"] and "98" in bad_num["missing_numbers"]
    bad_ent = guard.check_sentence("Victoire en 2018 contre l'Argentine.", support)
    assert not bad_ent["ok"] and "Argentine" in bad_ent["missing_entities"]
