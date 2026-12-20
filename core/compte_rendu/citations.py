"""Vérification des citations par comparaison des mots et des horodatages."""
from __future__ import annotations

import re
import unicodedata

from .transcription import sec

VERDICTS = ("juste", "douteuse", "déplacée", "absente", "non concluante")

MOTS_VIDES = set("""avec dans pour cette ces sont etre fait faire mais donc alors aussi plus tout tous toute toutes
comme quand quel quelle quels quelles leur leurs nous vous elle elles sans sous entre vers chez tres bien peut doit
faut ainsi encore apres avant depuis pendant parce selon ceux celle celui cela ceci etait avoir avait sera seront
quoi qui que dont lors meme autre autres deux trois chaque notamment egalement afin""".split())


def mots(s: str) -> set:
    """Mots porteurs de sens, sans accents, tronqués à 6 lettres (publie, publication → public).
    Les mots courts sont gardés s'ils portent un chiffre ou sont des sigles (T0, P3, LLM, RAG)."""
    s = "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))
    garde = lambda t: (len(t) >= 4 or any(c.isdigit() for c in t) or (len(t) >= 2 and t.isupper()))  # noqa: E731
    return {t.lower()[:6] for t in re.findall(r"[A-Za-z0-9]+", s) if garde(t) and t.lower() not in MOTS_VIDES}


def verifier_citations(cr: dict, g, lignes: list, avant: int = 10, apres: int = 90,
                       *, fin: float | None = None) -> list:
    """Pour chaque élément : ses mots sont-ils dits près de l'heure citée, ou bien mieux ailleurs ?

    juste            l'heure citée est dans la meilleure zone, ou presque
    déplacée         presque aucun mot de l'élément près de l'heure citée, alors qu'ils sont dits ailleurs : l'heure est fausse
    douteuse         le contenu est dit nettement mieux ailleurs (plus de 90 s plus loin), mais un peu aussi à l'heure citée
    absente          heure après la fin, ou aucune ligne à moins de 30 s
    non concluante   trop peu de mots, ou une reformulation trop libre pour trancher
    """
    secs = [x[0] for x in lignes]
    mots_l = [mots(x[2]) for x in lignes]
    fen, d, f = [], 0, 0  # fenêtre de mots autour de chaque ligne, par deux curseurs
    for i, s in enumerate(secs):
        while secs[d] < s - avant:
            d += 1
        while f < len(secs) and secs[f] <= s + apres:
            f += 1
        fen.append(set().union(*mots_l[d:f]))
    res = []
    for r in g.rubriques:
        for el in cr.get(r.id, []):
            h = el["horodatage"]
            instant = sec(h)
            v = {"rubrique": r.id, "horodatage": h, "texte": el.get("texte") or el.get("quoi")}
            if fin is not None and instant > fin:
                v.update(verdict="absente")
                res.append(v)
                continue
            proches = [i for i, s in enumerate(secs) if abs(s - instant) <= 30]
            if not proches:
                v.update(verdict="absente")
                res.append(v)
                continue
            e = mots(" ".join(str(el.get(k, "")) for k in ("texte", "quoi")))
            exactes = [i for i in proches if secs[i] == instant] or proches
            score = lambda i: len(e & fen[i]) / len(e) if e else 0.0  # noqa: E731
            cite = max(score(i) for i in exactes)
            best_i = max(range(len(secs)), key=score)
            best = score(best_i)
            v.update(score_cite=round(cite, 2), score_meilleur=round(best, 2))
            if len(e) < 3 or best < 0.25:
                v["verdict"] = "non concluante"
            elif cite >= 0.6 * best or abs(secs[best_i] - instant) <= 90:
                v["verdict"] = "juste"
            else:
                v.update(verdict="déplacée" if cite <= 0.15 and best >= 0.33 else "douteuse",
                         heure_probable=lignes[best_i][1])
                # Une heure mal citée peut conserver les bonnes minutes et secondes.
                for decal in (3600, -3600):
                    autre = [i for i, s in enumerate(secs) if abs(s - (instant + decal)) <= 30]
                    if autre and max(score(i) for i in autre) >= 0.6 * best:
                        i = max(autre, key=score)
                        v.update(heure_probable=lignes[i][1], note="heure perdue : minutes et secondes justes, heure fausse")
                        break
            res.append(v)
    return res


def compter(verifs: list, cr: dict, g) -> dict:
    """Le bloc « citations » de mesure.json."""
    return {"total": len(verifs), **{k: sum(v["verdict"] == k for v in verifs) for k in VERDICTS},
            "par_rubrique": {r.id: len(cr[r.id]) for r in g.rubriques},
            "derniere": max((v["horodatage"] for v in verifs), default=None)}
