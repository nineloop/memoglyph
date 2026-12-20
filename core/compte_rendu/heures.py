"""Recalage déterministe de l'heure citée, sans appel au modèle.

Les règles s'appliquent après la revalidation et avant le contrôle des citations.
  R2 « MM:SS:00 » : une heure au-delà de la dernière ligne de la transcription, qui finit par « :00 », est relue
     « 00:MM:SS » (« 46:31:00 » pour 46 min 31 s). Passe en premier.
  R3 « début de groupe » (forme compacte seulement, `fusion_s` > 0) : le modèle ne voit qu'une heure
     par groupe fusionné, celle de sa première ligne. Quand l'heure citée est celle d'un groupe de plusieurs lignes,
     elle devient celle de la ligne du groupe qui porte le plus de mots de l'élément (à égalité, la première).
     Passe après R2.
  R1 « heure perdue » : quand le contrôle des citations note « heure perdue » (minutes et secondes justes, heure
     fausse, essai à h ± 1 h), l'heure devient l'heure probable qu'il donne.
L'heure écrite par le modèle reste dans `cr.json`. L'élément réparé porte `heure_origine`,
que le rendu affiche (« heure réparée »).
"""
from __future__ import annotations

from . import citations as _cit
from .transcription import groupes_fusion, sec


def _elements(cr: dict, g):
    for r in g.rubriques:
        for el in cr.get(r.id, []):
            yield r.id, el


def reparer_heures(cr: dict, g, lignes: list, fusion_s: int = 0) -> list:
    """Répare `cr` en place. Renvoie une entrée par élément réparé : rubrique, règle, heure avant, heure après.
    `fusion_s` : celui de la forme compacte vue par le modèle ; 0 (ligne à ligne) n'active pas R3."""
    fin = max(x[0] for x in lignes)
    faites = []

    def poser(rid, el, nouvelle, regle):
        faites.append({"rubrique": rid, "regle": regle, "avant": el["horodatage"], "apres": nouvelle})
        el.setdefault("heure_origine", el["horodatage"])
        el["horodatage"] = nouvelle

    for rid, el in _elements(cr, g):                       # R2
        h = el["horodatage"]
        if h.endswith(":00") and sec(h) > fin and int(h[:2]) < 60:
            poser(rid, el, f"00:{h[:2]}:{h[3:5]}", "R2 MM:SS:00")
    if fusion_s > 0:                                        # R3
        debut = {lignes[gr[0]][0]: gr for gr in groupes_fusion(lignes, fusion_s) if len(gr) > 1}
        for rid, el in _elements(cr, g):
            gr = debut.get(sec(el["horodatage"]))
            if not gr:
                continue
            e = _cit.mots(" ".join(str(el.get(k, "")) for k in ("texte", "quoi")))
            meilleure = max(gr, key=lambda i: (len(e & _cit.mots(lignes[i][2])), -i))
            if lignes[meilleure][1] != el["horodatage"] and len(e & _cit.mots(lignes[meilleure][2])) > len(e & _cit.mots(lignes[gr[0]][2])):
                poser(rid, el, lignes[meilleure][1], "R3 début de groupe")
    verifs = _cit.verifier_citations(cr, g, lignes)         # R1, sur les heures déjà relues par R2
    for (rid, el), v in zip(_elements(cr, g), verifs):
        if "heure perdue" in v.get("note", "") and v.get("heure_probable"):
            poser(rid, el, v["heure_probable"], "R1 heure perdue")
    return faites


def compter_reparations(faites: list) -> dict:
    return {"total": len(faites), "R2 MM:SS:00": sum(f["regle"].startswith("R2") for f in faites),
            "R1 heure perdue": sum(f["regle"].startswith("R1") for f in faites),
            **({"R3 début de groupe": n} if (n := sum(f["regle"].startswith("R3") for f in faites)) else {})}
