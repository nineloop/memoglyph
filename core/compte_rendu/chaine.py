"""La chaîne de l'étape 2, de bout en bout : préparer, appeler, revalider, vérifier, rendre, écrire.

    prep = preparer(transcription, "projet", projet)          # aucune entrée réseau, peut lever avant tout appel
    res  = produire(prep, Reglages(modele="local:mon-modele"))  # un appel au modèle
    ecrire_sorties(res, dossier)                                # cr.json, citations.json, cr.md, index.jsonl, mesure.json

En cas de `SortieTronquee` ou `SortieInvalide`, `ecrire_echec(exc, dossier)` garde un diagnostic sans texte fournisseur.
`relire(texte_json, prep)` refait vérification et rendu sur une réponse déjà reçue, sans appel (option --depuis).
"""
from __future__ import annotations

import json
from math import isfinite
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional, Union

import httpx

from core.media import secondes_depuis_horodatage
from core.points_reprise import ecrire_atomiquement

from . import citations as _cit
from . import rendu as _rendu
from .contrat import Gabarit, Projet, charger_gabarit, consigne, revalider
from .erreurs import SortieInvalide, SortieTronquee
from .fournisseurs import Reglages, appeler, cout, reglages_effectifs, resoudre
from .transcription import analyser_transcription, lire_transcription, texte_pour_modele
from .heures import compter_reparations, reparer_heures


@dataclass
class Preparation:
    gabarit: Gabarit
    projet: Optional[Projet]
    meta: dict
    lignes: list
    systeme: str
    transcript: str
    fusion_s: int = 0           # durée maximale des regroupements de répliques, en secondes


@dataclass
class Resultat:
    gabarit: Gabarit
    meta: dict
    texte: str                  # la réponse brute du modèle : source de vérité, écrite telle quelle dans cr.json
    cr: dict                    # la même, revalidée
    verifs: list
    mesure: dict
    etiquette: str              # le modèle (ou « relu depuis … ») tel qu'il apparaît dans cr.md et index.jsonl
    jeton: str = _rendu.JETON_DEFAUT
    appel: bool = True          # False pour relire()
    markdown: str = field(init=False)
    index: list = field(init=False)

    def __post_init__(self):
        self.markdown = _rendu.en_markdown(self.cr, self.gabarit, self.meta, self.verifs, self.etiquette, self.jeton)
        self.index = _rendu.en_index(self.cr, self.gabarit, self.meta, self.verifs, self.etiquette)


def preparer(transcription: Union[str, Path], gabarit: Union[str, Path, Gabarit] = "projet",
             projet: Optional[Projet] = None, fusion_s: int = 0) -> Preparation:
    meta, lignes = lire_transcription(transcription)
    return _preparer(meta, lignes, gabarit, projet, fusion_s)


def preparer_texte(texte: str, meta: dict, gabarit: Union[str, Path, Gabarit],
                   projet: Optional[Projet] = None, fusion_s: int = 0) -> Preparation:
    """Prépare un transcript déjà lu et séparé de son front matter par la bibliothèque."""
    _, lignes = analyser_transcription(texte)
    return _preparer(meta, lignes, gabarit, projet, fusion_s)


def _preparer(meta, lignes, gabarit, projet, fusion_s) -> Preparation:
    g = gabarit if isinstance(gabarit, Gabarit) else charger_gabarit(gabarit)
    return Preparation(g, projet, meta, lignes, consigne(g, projet), texte_pour_modele(lignes, fusion_s), fusion_s)


def _fin_audio(prep: Preparation) -> float:
    duree = prep.meta.get("duration")
    try:
        fin = duree if type(duree) in (int, float) else secondes_depuis_horodatage(duree)
    except ValueError:
        fin = 0
    return fin if 0 < fin and isfinite(fin) else max(ligne[0] for ligne in prep.lignes)


def _finir(prep: Preparation, texte: str, m: dict, etiquette: str, jeton: str, appel: bool) -> Resultat:
    g = prep.gabarit
    m.update(gabarit=f"{g.id} v{g.version}", lignes_transcript=len(prep.lignes),
             date_utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"))
    try:
        cr = revalider(texte, g, m.get("fin"), m)
    except (SortieTronquee, SortieInvalide) as e:
        m["json_valide"] = False
        m["erreur"] = e.details.get("erreur")
        raise
    m["json_valide"] = True
    # La mesure conserve les verdicts avant et après le recalage des heures.
    m["citations_avant_reparation"] = _cit.compter(_cit.verifier_citations(cr, g, prep.lignes), cr, g)
    reparees = reparer_heures(cr, g, prep.lignes, prep.fusion_s)
    m["heures_reparees"] = compter_reparations(reparees)
    verifs = _cit.verifier_citations(cr, g, prep.lignes, fin=_fin_audio(prep))
    m["citations"] = _cit.compter(verifs, cr, g)
    return Resultat(g, prep.meta, texte, cr, verifs, m, etiquette, jeton, appel)


def produire(prep: Preparation, reglages: Optional[Reglages] = None, client: Optional[httpx.Client] = None,
             jeton: str = _rendu.JETON_DEFAUT, dormir: Optional[Callable[[float], None]] = None, *,
             generer: Optional[Callable[[Preparation, Reglages], tuple[str, dict]]] = None,
             avant_envoi: Optional[Callable[[str, bool], None]] = None,
             env: Optional[dict[str, str]] = None) -> Resultat:
    r = reglages_effectifs(reglages, prep.projet)
    fournisseur, mid = resoudre(r.modele)
    if generer is None:
        kw = {"dormir": dormir} if dormir else {}
        texte, m = appeler(fournisseur, mid, prep.systeme, prep.transcript, prep.gabarit, r, client=client,
                           avant_envoi=avant_envoi, **({"env": env} if env is not None else {}), **kw)
    else:
        texte, m = generer(prep, r)
    return _finir(prep, texte, m, mid, jeton, True)


def relire(texte: str, prep: Preparation, source: str = "", jeton: str = _rendu.JETON_DEFAUT) -> Resultat:
    """Vérifier et rendre un cr.json existant, sans appeler de modèle."""
    etiquette = f"relu depuis {Path(source).parent.name}" if source else "relu"
    return _finir(prep, texte, {"source": source}, etiquette, jeton, False)


def estimer(prep: Preparation, reglages: Optional[Reglages] = None, *, supplement_invite: str = "") -> dict:
    """Estime les jetons et le coût sans appel au modèle."""
    r = reglages_effectifs(reglages, prep.projet)
    fournisseur, mid = resoudre(r.modele)
    ent = int(len((prep.systeme + prep.transcript + supplement_invite).encode()) * 0.5)
    sor = 5000 + (4000 if fournisseur in ("anthropic", "openai") else 0)  # compte rendu + réflexion éventuelle
    return {"modele": mid, "jetons_lus_estimes": ent, "jetons_produits_estimes": sor,
            "cout_estime_dollars": cout(mid, ent, sor)}


def _json(x) -> str:
    return json.dumps(x, indent=1, ensure_ascii=False)


def ecrire_sorties(res: Resultat, dossier: Union[str, Path]) -> Path:
    d = Path(dossier)
    d.mkdir(parents=True, exist_ok=True)
    if res.appel:
        (d / "cr.json").write_text(res.texte, encoding="utf-8")
    (d / "citations.json").write_text(_json(res.verifs), encoding="utf-8")
    (d / "cr.md").write_text(res.markdown, encoding="utf-8")
    with open(d / "index.jsonl", "w", encoding="utf-8") as f:
        for x in res.index:
            f.write(json.dumps(x, ensure_ascii=False) + "\n")
    (d / "mesure.json").write_text(_json(res.mesure), encoding="utf-8")
    return d


def ecrire_echec(exc: Union[SortieTronquee, SortieInvalide], dossier: Union[str, Path], appel: bool = True) -> Path:
    """Conserve le code et les compteurs, sans écrire la réponse ni ses champs libres."""
    d = Path(dossier)
    d.mkdir(mode=0o700, parents=True, exist_ok=True)
    if d.is_symlink():
        raise OSError("Dossier de diagnostic invalide")
    nombres = ("jetons_lus", "jetons_produits", "jetons_raisonnement", "temps_s", "essais", "lignes_transcript")
    mesure = {cle: exc.mesure[cle] for cle in nombres if type(exc.mesure.get(cle)) in (int, float)}
    if appel:
        ecrire_atomiquement(d / "cr.json", _json({"code": exc.code}).encode("utf-8"))
    ecrire_atomiquement(d / "mesure.json", _json({"code": exc.code, "json_valide": False, **mesure}).encode("utf-8"))
    return d
