"""La transcription : en-tête YAML facultatif, puis une ligne par réplique au format [hh:mm:ss] texte.

Une transcription avec locuteurs, écrite par l'application (`core/writer_md.py`), a des lignes
`**Speaker N** [hh:mm:ss] texte`. Le locuteur est gardé à part (`Ligne.locuteur`) : il ne fait pas partie du
texte, auquel le contrôle des citations compare. Le modèle reçoit une étiquette courte (`S2 : texte`)."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Optional, Union

import yaml

from .erreurs import FichierIntrouvable, TranscriptNonCitable

LIGNE = re.compile(r"^\[(\d{2}):(\d{2}):(\d{2})\] ?(.*)$")
LIGNE_LOCUTEUR = re.compile(r"^\*\*([^*]+)\*\* \[(\d{2}):(\d{2}):(\d{2})\] ?(.*)$")
SPEAKER_N = re.compile(r"^Speaker (\d+|\?)$")


class Ligne(tuple):
    """(secondes: int, "hh:mm:ss": str, texte: str), comme avant ; le locuteur éventuel est un attribut à part."""

    def __new__(cls, secondes: int, horodatage: str, texte: str, locuteur: Optional[str] = None):
        o = super().__new__(cls, (secondes, horodatage, texte))
        o.locuteur = locuteur
        return o


def etiquette_courte(locuteur: str) -> str:
    """« Speaker 2 » -> « S2 », « Speaker ? » -> « S? » ; toute autre étiquette (un nom) reste telle quelle."""
    m = SPEAKER_N.match(locuteur)
    return f"S{m.group(1)}" if m else locuteur


def analyser_transcription(texte: str, nom: str = "transcription") -> tuple[dict, list[Ligne]]:
    meta, corps = {}, texte
    if texte.startswith("---"):
        tete, corps = texte[3:].split("\n---\n", 1)
        meta = yaml.safe_load(tete) or {}
    lignes = []
    for x in corps.splitlines():
        m, ml = LIGNE.match(x), None
        if m:
            loc, (h, mi, s, t) = None, m.groups()
        elif ml := LIGNE_LOCUTEUR.match(x):
            loc, h, mi, s, t = ml.groups()
            loc = loc.strip()
        else:
            continue
        lignes.append(Ligne(int(h) * 3600 + int(mi) * 60 + int(s), f"{h}:{mi}:{s}", t, loc))
    if not lignes:
        raise TranscriptNonCitable(f"{nom} : aucune ligne [hh:mm:ss] trouvée", source=nom)
    return meta, lignes


def lire_transcription(path: Union[str, Path]) -> tuple[dict, list[Ligne]]:
    path = Path(path)
    if not path.is_file():
        raise FichierIntrouvable(f"{path} : fichier introuvable", chemin=str(path))
    return analyser_transcription(path.read_text(encoding="utf-8"), str(path))


def groupes_fusion(lignes: list[Ligne], fusion_s: int) -> list[list[int]]:
    """Les groupes de la forme compacte, en indices de `lignes` : lignes consécutives d'un même locuteur (ou toutes,
    sans locuteurs), la ligne ajoutée commençant au plus `fusion_s` secondes après la première du groupe."""
    groupes: list[list[int]] = []
    for i, ligne in enumerate(lignes):
        loc = getattr(ligne, "locuteur", None)
        if (groupes and getattr(lignes[groupes[-1][0]], "locuteur", None) == loc
                and ligne[0] - lignes[groupes[-1][0]][0] <= fusion_s):
            groupes[-1].append(i)
        else:
            groupes.append([i])
    return groupes


def texte_pour_modele(lignes: list[Ligne], fusion_s: int = 0) -> str:
    """Ce qui part en message utilisateur : les lignes horodatées seules, sans l'en-tête.
    Sans locuteurs, chaque réplique garde son texte seul. Avec locuteurs, elle prend la forme `[hh:mm:ss] S2 : texte`.

    `fusion_s` > 0 : les lignes consécutives d'un même locuteur (ou toutes, sans locuteurs)
    sont jointes tant que la ligne ajoutée commence au plus `fusion_s` secondes après la première du groupe ; le
    groupe garde l'heure de sa première ligne. Seul le modèle voit cette forme : le contrôle des citations et la
    réparation des heures travaillent toujours sur `lignes`, la transcription entière."""
    if fusion_s > 0:
        lignes = [Ligne(lignes[g[0]][0], lignes[g[0]][1], " ".join(lignes[i][2] for i in g if lignes[i][2]),
                        getattr(lignes[g[0]], "locuteur", None)) for g in groupes_fusion(lignes, fusion_s)]
    return "\n".join(f"[{ligne[1]}] {etiquette_courte(ligne.locuteur)} : {ligne[2]}" if getattr(ligne, "locuteur", None)
                     else f"[{ligne[1]}] {ligne[2]}" for ligne in lignes)


def sec(h: str) -> int:
    return int(h[:2]) * 3600 + int(h[3:5]) * 60 + int(h[6:8])
