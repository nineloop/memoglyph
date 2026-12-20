"""Mise à jour d'une installation de Memoglyph vers une version publiée (lancée par `./update.sh`).

    ./update.sh                     # dernière version publiée
    ./update.sh --version v1.4.0    # une version donnée
    ./update.sh --a-blanc           # montre ce qui serait fait, sans rien changer

Le script lit la version en place, refuse une arborescence modifiée, arrête l'instance par
`./stop.sh`, sauvegarde par `tools/sauvegarder.py`, passe à l'étiquette cible
(`git fetch --tags`, `git checkout`), réinstalle les dépendances (`uv sync --locked`, groupe `diar`
par défaut, puis `npm --prefix ui ci`) et relance par `./start.sh`, qui attend que l'API et
l'interface répondent. Une étape qui échoue après le changement de version ramène la version de
départ.

Jamais de `git pull`, jamais de `--force`, aucune suppression, `.env` jamais lu au-delà de la
présence de `HF_TOKEN` et jamais écrit. La branche locale `main` n'est jamais touchée.

`update.sh` exécute une COPIE de ce fichier : `git checkout` le remplace pendant qu'il tourne.
Il n'importe donc rien du dépôt, seulement la bibliothèque standard.
"""
from __future__ import annotations

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Optional

URL_PUBLIQUE = re.compile(r"github\.com[:/]nineloop/memoglyph(?:\.git)?/?$")
ETIQUETTE = re.compile(r"^v(\d+)\.(\d+)\.(\d+)$")
CLE_ENV = re.compile(r"^\s*#?\s*([A-Z][A-Z0-9_]{2,})\s*=")
TABLEAU = "tools/mise_a_jour.json"
BASES = ("output", "index.db", "auth.db", "usage.db")


class Refus(Exception):
    """Arrêt propre, avant ou après changement : le message dit pourquoi et quoi faire."""


# --- Petites briques -------------------------------------------------------------------------

def _version(etiquette: str) -> Optional[tuple[int, int, int]]:
    m = ETIQUETTE.match(etiquette)
    return (int(m[1]), int(m[2]), int(m[3])) if m else None


def _git(racine: Path, *args: str, verifier: bool = True) -> subprocess.CompletedProcess:
    r = subprocess.run(["git", "-C", str(racine), *args], capture_output=True, text=True)
    if verifier and r.returncode != 0:
        raise Refus(f"git {' '.join(args)} a échoué : {r.stderr.strip() or r.stdout.strip()}")
    return r


def _sortie(racine: Path, *args: str) -> Optional[str]:
    r = _git(racine, *args, verifier=False)
    return r.stdout.strip() if r.returncode == 0 else None


def _lancer(commande: list[str], racine: Path) -> int:
    print(f"   $ {' '.join(commande)}", flush=True)
    return subprocess.run(commande, cwd=racine).returncode


# --- État de départ ---------------------------------------------------------------------------

def remote_public(racine: Path) -> str:
    """Le remote dont l'URL (telle qu'écrite dans la configuration) est le dépôt public."""
    lignes = _sortie(racine, "config", "--get-regexp", r"^remote\..*\.url$") or ""
    for ligne in lignes.splitlines():
        cle, _, url = ligne.partition(" ")
        if URL_PUBLIQUE.search(url.strip()):
            return cle[len("remote."):-len(".url")]
    raise Refus("Aucun remote ne vise github.com/nineloop/memoglyph : ce script met à jour un clone "
                "du dépôt public. Vérifiez `git remote -v`.")


def version_en_place(racine: Path) -> str:
    return (_sortie(racine, "describe", "--tags", "--exact-match", "--match", "v*", "HEAD")
            or _sortie(racine, "describe", "--tags", "--match", "v*", "HEAD")
            or _sortie(racine, "rev-parse", "--short", "HEAD") or "?")


def reference_de_depart(racine: Path) -> str:
    """Où revenir en cas d'échec : la branche en cours, sinon l'étiquette exacte, sinon le commit."""
    return (_sortie(racine, "symbolic-ref", "-q", "--short", "HEAD")
            or _sortie(racine, "describe", "--tags", "--exact-match", "--match", "v*", "HEAD")
            or _sortie(racine, "rev-parse", "HEAD") or "HEAD")


def verifier_arborescence(racine: Path) -> None:
    modifs = (_sortie(racine, "status", "--porcelain") or "").splitlines()
    if modifs:
        liste = "\n".join(f"     {m}" for m in modifs[:20])
        plus = f"\n     … et {len(modifs) - 20} autre(s)" if len(modifs) > 20 else ""
        raise Refus("Des fichiers du dépôt sont modifiés ou ajoutés : la mise à jour les écraserait "
                    f"ou s'y heurterait.\n{liste}{plus}\n   Rangez-les (ou `git stash`), puis relancez.")


def etiquettes_en_conflit(racine: Path, remote: str) -> list[str]:
    """Étiquettes `v*` locales qui ne visent pas le même commit que l'étiquette publique de même nom."""
    distantes: dict[str, str] = {}
    for ligne in (_git(racine, "ls-remote", "--tags", remote).stdout or "").splitlines():
        sha, _, ref = ligne.partition("\t")
        nom = ref.removeprefix("refs/tags/")
        if nom.endswith("^{}"):
            distantes[nom[:-3]] = sha          # commit visé par une étiquette annotée
        else:
            distantes.setdefault(nom, sha)
    conflits = []
    for nom, sha in sorted(distantes.items()):
        if not ETIQUETTE.match(nom):
            continue
        local = _sortie(racine, "rev-parse", "-q", "--verify", f"refs/tags/{nom}^{{commit}}")
        if local and local != sha:
            conflits.append(nom)
    return conflits


def ancien_historique(racine: Path, remote: str) -> bool:
    if not _sortie(racine, "rev-parse", "-q", "--verify", "refs/heads/main"):
        return False
    if not _sortie(racine, "rev-parse", "-q", "--verify", f"refs/remotes/{remote}/main"):
        return False
    return _git(racine, "merge-base", "--is-ancestor", "main", f"{remote}/main",
                verifier=False).returncode != 0


def choisir_cible(racine: Path, demandee: Optional[str]) -> str:
    if demandee is not None:
        if not ETIQUETTE.match(demandee):
            raise Refus(f"« {demandee} » n'est pas une version publiée : la cible est une étiquette "
                        "vX.Y.Z, jamais une branche.")
        if not _sortie(racine, "rev-parse", "-q", "--verify", f"refs/tags/{demandee}"):
            raise Refus(f"La version {demandee} n'existe pas dans le dépôt public.")
        return demandee
    versions = [e for e in (_sortie(racine, "tag", "-l", "v*") or "").split() if ETIQUETTE.match(e)]
    if not versions:
        raise Refus("Aucune version publiée trouvée (étiquettes vX.Y.Z).")
    return max(versions, key=_version)


def version_de_base(depart: str) -> Optional[tuple[int, int, int]]:
    """`v1.3.1` ou `v1.3.1-4-gabc123` → (1, 3, 1) ; autre chose → None (version inconnue)."""
    return _version(depart.split("-", 1)[0])


# --- Ce que la cible apporte ------------------------------------------------------------------

def _fichier_a(racine: Path, ref: str, chemin: str) -> Optional[str]:
    r = _git(racine, "show", f"{ref}:{chemin}", verifier=False)
    return r.stdout if r.returncode == 0 else None


def cles_env(texte: Optional[str]) -> set[str]:
    return {m[1] for ligne in (texte or "").splitlines() if (m := CLE_ENV.match(ligne))}


def changements_env(racine: Path, depart: str, cible: str) -> tuple[list[str], list[str]]:
    avant = cles_env(_fichier_a(racine, depart, ".env.example"))
    apres = cles_env(_fichier_a(racine, cible, ".env.example"))
    return sorted(apres - avant), sorted(avant - apres)


def etapes_propres(racine: Path, depart: str, cible: str) -> list[str]:
    """Les étapes du tableau de la CIBLE pour les versions traversées (départ exclu, cible incluse)."""
    texte = _fichier_a(racine, cible, TABLEAU)
    if not texte:
        return []
    try:
        versions = json.loads(texte).get("versions", {})
    except (ValueError, AttributeError):
        return [f"(le tableau {TABLEAU} de {cible} est illisible : rien n'en est tiré)"]
    bas, haut = version_de_base(depart), _version(cible)
    etapes = []
    for nom in sorted((v for v in versions if _version(v)), key=_version):
        if haut and _version(nom) <= haut and (bas is None or _version(nom) > bas):
            etapes += [f"{nom} : {e}" for e in versions[nom]]
    return etapes


def compagnon_change(racine: Path, depart: str, cible: str) -> bool:
    return _git(racine, "diff", "--quiet", depart, cible, "--", "compagnon/",
                verifier=False).returncode == 1


def diarisation_installee(racine: Path) -> bool:
    """`pyannote.audio` présent dans le `.venv` : son dossier d'installation porte le nom normalisé
    `pyannote_audio-<version>.dist-info` (tiret bas), l'ancienne forme `pyannote.audio-…` reste reconnue."""
    motif = str(racine / ".venv" / "lib" / "python*" / "site-packages" / "pyannote[._]audio-*.dist-info")
    return bool(glob.glob(motif))


def hf_token_present(racine: Path) -> bool:
    """Présence seulement : une variable non vide, ou une ligne `HF_TOKEN=` non vide dans `.env`.
    La valeur n'est ni gardée, ni affichée."""
    if os.environ.get("HF_TOKEN", "").strip():
        return True
    env = racine / ".env"
    if not env.is_file():
        return False
    for ligne in env.read_text(encoding="utf-8", errors="replace").splitlines():
        cle, egal, valeur = ligne.partition("=")
        if egal and cle.strip().removeprefix("export ").strip() == "HF_TOKEN":
            if valeur.strip().strip("'\"").strip():
                return True
    return False


# --- Le passage --------------------------------------------------------------------------------

def commandes_uv(diar: bool) -> list[str]:
    return ["uv", "sync", "--locked", *(["--group", "diar"] if diar else [])]


def commandes_npm(audit: bool) -> list[str]:
    return ["npm", "--prefix", "ui", "ci", *([] if audit else ["--no-audit"])]


def afficher_reseau(args: argparse.Namespace, diar: bool) -> None:
    print("🌐 Réseau" + (" (à blanc : seules les lectures de GitHub sont faites)" if args.a_blanc else "")
          + " :")
    if not args.hors_ligne:
        print("   • git fetch --tags, git ls-remote → GitHub (dépôt public)")
    print(f"   • {' '.join(commandes_uv(diar))} → PyPI pour tout paquet absent du cache de uv"
          + (" ; le groupe diar tire torch (lourd)" if diar else ""))
    print(f"   • {' '.join(commandes_npm(not args.sans_audit))} → registre npm"
          + ("" if args.sans_audit else ", plus l'audit (liste des paquets envoyée au registre)"))
    if args.compagnon:
        print("   • make companion → aucun réseau")
    print("   • ./start.sh → local ; les modèles se téléchargent au premier usage, pas ici")


def commande_sauvegarde(racine: Path, vers: Path) -> list[str]:
    """La commande de sauvegarde, la même à blanc et pour de vrai : l'interpréteur du `.venv` s'il
    existe (celui des dépendances de l'installation), sinon celui qui exécute ce script."""
    python = racine / ".venv" / "bin" / "python"
    interprete = str(python) if python.exists() else sys.executable
    return [interprete, "tools/sauvegarder.py", "sauvegarder", "--vers", str(vers.expanduser()),
            "--racine", str(racine)]


def sauvegarder(racine: Path, vers: Path) -> Optional[str]:
    if not any((racine / n).exists() for n in BASES):
        print("ℹ️  Rien à sauvegarder (ni output/ ni base) : étape passée.")
        return None
    r = subprocess.run(commande_sauvegarde(racine, vers), cwd=racine, capture_output=True, text=True)
    sys.stdout.write(r.stdout)
    sys.stderr.write(r.stderr)
    if r.returncode != 0:
        raise Refus("La sauvegarde a échoué : rien n'a été changé.")
    m = re.search(r"Sauvegarde : (.+)", r.stdout)
    return m[1].strip() if m else str(vers)


def revenir(racine: Path, depart_ref: str, diar_avant: bool, audit: bool,
            sauvegarde: Optional[str]) -> None:
    print(f"↩️  Retour à la version de départ ({depart_ref}) :")
    ok = _lancer(["git", "checkout", "--quiet", depart_ref], racine) == 0
    ok = ok and _lancer(commandes_uv(diar_avant), racine) == 0
    ok = ok and _lancer(commandes_npm(audit), racine) == 0
    print("   Version de départ remise." if ok else
          "   ❌ Le retour n'a pas abouti entièrement : relancez les commandes ci-dessus à la main.")
    if sauvegarde:
        print("   Les données n'ont pas été touchées. Pour restaurer quand même la sauvegarde :\n"
              f"     python tools/sauvegarder.py restaurer {sauvegarde} --forcer")


def analyser(argv: Optional[list[str]]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(prog="./update.sh",
                                 description="Met à jour Memoglyph vers une version publiée.")
    ap.add_argument("--version", help="version cible vX.Y.Z (défaut : la dernière publiée)")
    ap.add_argument("--a-blanc", action="store_true", help="montre ce qui serait fait, sans rien changer")
    ap.add_argument("--hors-ligne", action="store_true",
                    help="avec --a-blanc : ne consulte pas GitHub (étiquettes déjà présentes seulement)")
    ap.add_argument("--sans-diarisation", action="store_true", help="ne pas installer le groupe diar")
    ap.add_argument("--retirer-diarisation", action="store_true",
                    help="avec --sans-diarisation : accepter de désinstaller un groupe diar présent")
    ap.add_argument("--sans-sauvegarde", action="store_true", help="ne pas sauvegarder avant")
    ap.add_argument("--vers", type=Path, default=Path("~/Sauvegardes"),
                    help="dossier de la sauvegarde (défaut : ~/Sauvegardes)")
    ap.add_argument("--sans-audit", action="store_true", help="npm ci --no-audit")
    ap.add_argument("--compagnon", action="store_true", help="reconstruire le compagnon s'il a changé")
    ap.add_argument("--forcer", action="store_true", help="transmis à ./stop.sh : arrête malgré un traitement")
    ap.add_argument("--retour-arriere", action="store_true", help="autoriser une version plus ancienne")
    ap.add_argument("--sans-demarrage", action="store_true", help="ne pas relancer l'instance à la fin")
    ap.add_argument("--racine", type=Path, default=Path.cwd(), help=argparse.SUPPRESS)
    args = ap.parse_args(argv)
    if args.hors_ligne and not args.a_blanc:
        ap.error("--hors-ligne ne va qu'avec --a-blanc")
    if args.retirer_diarisation and not args.sans_diarisation:
        ap.error("--retirer-diarisation ne va qu'avec --sans-diarisation")
    return args


def principal(argv: Optional[list[str]] = None) -> int:
    args = analyser(argv)
    racine = args.racine.resolve()
    try:
        return _passage(args, racine)
    except Refus as exc:
        print(f"❌ {exc}", file=sys.stderr)
        return 2


def _passage(args: argparse.Namespace, racine: Path) -> int:
    if _sortie(racine, "rev-parse", "--show-toplevel") is None:
        raise Refus(f"{racine} n'est pas un clone git de Memoglyph.")
    verifier_arborescence(racine)
    remote = remote_public(racine)
    depart, depart_ref = version_en_place(racine), reference_de_depart(racine)
    depart_sha = _sortie(racine, "rev-parse", "HEAD") or depart_ref
    diar_avant = diarisation_installee(racine)
    diar = not args.sans_diarisation
    if not diar and diar_avant and not args.retirer_diarisation:
        raise Refus("La diarisation est installée : sans --group diar, `uv sync` la désinstallerait. "
                    "Gardez-la (sans --sans-diarisation) ou ajoutez --retirer-diarisation.")
    if not args.a_blanc:
        manquants = [c for c in ("uv", "npm") if shutil.which(c) is None]
        if manquants:
            raise Refus(f"Commande(s) introuvable(s) : {', '.join(manquants)}. Voir docs/installation.md.")

    afficher_reseau(args, diar)
    if not args.hors_ligne:
        conflits = etiquettes_en_conflit(racine, remote)
        if conflits:
            raise Refus("Étiquettes locales différentes des étiquettes publiques de même nom (clone "
                        f"d'avant le passage en public) : {', '.join(conflits)}. Le script ne les remplace "
                        f"pas. Si vous le voulez : `git fetch {remote} --tags --force`, puis relancez.")
        _git(racine, "fetch", "--quiet", "--tags", remote)
    if ancien_historique(racine, remote):
        print(f"ℹ️  La branche locale main ne suit pas {remote}/main (historique d'avant le passage en "
              "public). Elle n'est pas touchée : la mise à jour passe par les étiquettes.")

    cible = choisir_cible(racine, args.version)
    print(f"📦 Version en place : {depart} ; cible : {cible}")
    if _sortie(racine, "rev-parse", f"{cible}^{{commit}}") == depart_sha:
        print("✅ Déjà à jour : rien à faire.")
        return 0
    bas = version_de_base(depart)
    if bas is not None and _version(cible) < bas and not args.retour_arriere:
        raise Refus(f"{cible} est plus ancienne que {depart} : ajoutez --retour-arriere pour y revenir "
                    "(les données récentes peuvent ne pas être lues par une version ancienne).")

    ajoutees, retirees = changements_env(racine, depart_sha, cible)
    etapes = etapes_propres(racine, depart, cible)
    compagnon = compagnon_change(racine, depart_sha, cible)
    if ajoutees:
        print(f"🔑 Clés nouvelles dans .env.example (à ajouter à .env si besoin) : {', '.join(ajoutees)}")
    if retirees:
        print(f"🔑 Clés retirées de .env.example : {', '.join(retirees)}")
    for e in etapes:
        print(f"📝 {e}")
    if compagnon:
        print("🎙️  Le compagnon a changé." + ("" if args.compagnon else
              " Pour le reconstruire : make companion (ou --compagnon). macOS peut redemander le micro "
              "et le son du système si la signature est ad hoc."))
    if diar:
        print("🗣️  Diarisation installée (groupe diar). Elle demande HF_TOKEN dans .env et les conditions "
              "du modèle pyannote acceptées (voir .env.example) ; sans elles, transcriptions sans locuteurs.")
        if not hf_token_present(racine):
            print("   ⚠️  HF_TOKEN absent de .env et de l'environnement.")

    plan = [["./stop.sh", *(["--forcer"] if args.forcer else [])]]
    if not args.sans_sauvegarde:
        plan.append(commande_sauvegarde(racine, args.vers))
    plan += [["git", "checkout", cible], commandes_uv(diar), commandes_npm(not args.sans_audit)]
    if args.compagnon and compagnon:
        plan.append(["make", "companion"])
    if not args.sans_demarrage:
        plan.append(["./start.sh"])
    if args.a_blanc:
        print("🔎 À blanc : voici ce qui serait lancé, rien n'a été changé.")
        for c in plan:
            print(f"   $ {' '.join(c)}")
        return 0

    print("⏹️  Arrêt de l'instance :")
    if _lancer(plan[0], racine) != 0:
        raise Refus("./stop.sh a refusé d'arrêter (voir ci-dessus) : rien n'a été changé.")
    sauvegarde = None
    if not args.sans_sauvegarde:
        print("💾 Sauvegarde :")
        sauvegarde = sauvegarder(racine, args.vers)

    print(f"⬆️  Passage à {cible} :")
    etapes_apres = [["git", "checkout", "--quiet", cible], commandes_uv(diar),
                    commandes_npm(not args.sans_audit)]
    if args.compagnon and compagnon:
        etapes_apres.append(["make", "companion"])
    for c in etapes_apres:
        if _lancer(c, racine) != 0:
            print(f"❌ Échec de : {' '.join(c)}", file=sys.stderr)
            revenir(racine, depart_ref, diar_avant, not args.sans_audit, sauvegarde)
            return 1

    if args.sans_demarrage:
        print(f"✅ {depart} → {cible}. Relancez avec ./start.sh.")
        return 0
    # `./start.sh` attend lui-même `/api/health` et l'interface, puis affiche l'adresse : son code
    # de sortie fait foi, sa sortie passe telle quelle.
    print("▶️  Relance :")
    if _lancer(["./start.sh"], racine) != 0:
        print(f"⚠️  {depart} → {cible} fait, mais ./start.sh a échoué (voir ci-dessus).", file=sys.stderr)
        return 1
    print(f"✅ {depart} → {cible}. Memoglyph répond à l'adresse affichée ci-dessus par ./start.sh.")
    return 0


if __name__ == "__main__":
    sys.exit(principal())
