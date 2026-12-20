"""`./update.sh` (tools/mettre_a_jour.py) sur un dépôt de test, sans réseau.

Le « dépôt public » est un dépôt nu local : le clone garde l'URL de GitHub dans sa configuration
et `url.<chemin>.insteadOf` la réécrit vers le dépôt local. `uv`, `npm`, `make`, `stop.sh`,
`start.sh` et `tools/sauvegarder.py` sont factices et notent leurs appels dans un journal.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from tools import mettre_a_jour as maj

URL = "https://github.com/nineloop/memoglyph.git"


def _git(cwd: Path, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@example.org",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@example.org"}
    return subprocess.run(["git", "-C", str(cwd), *args], check=True, capture_output=True,
                          text=True, env=env).stdout.strip()


def _ecrire(racine: Path, chemin: str, texte: str, executable: bool = False) -> None:
    f = racine / chemin
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(texte, encoding="utf-8")
    if executable:
        f.chmod(0o755)


FAUX_STOP = '#!/bin/sh\necho "stop.sh $*" >> "$MAJ_JOURNAL"\nexit "${MAJ_STOP_CODE:-0}"\n'
FAUX_START = ('#!/bin/sh\necho "start.sh $*" >> "$MAJ_JOURNAL"\n'
              'echo "   • App locale → http://127.0.0.1:9200"\nexit "${MAJ_START_CODE:-0}"\n')
FAUX_SAUVEGARDE = (
    "import sys, os\n"
    "open(os.environ['MAJ_JOURNAL'], 'a').write('sauvegarder ' + ' '.join(sys.argv[1:]) + '\\n')\n"
    "print('✓ Sauvegarde : ' + sys.argv[sys.argv.index('--vers') + 1] + '/memoglyph-test')\n"
)


@pytest.fixture
def depot(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Dépôt public à trois versions (v1.3.0, v1.3.1, v1.4.0) et une installation sur v1.3.1."""
    journal = tmp_path / "journal.txt"
    journal.write_text("", encoding="utf-8")
    bin_ = tmp_path / "bin"
    for nom in ("uv", "npm", "make"):
        _ecrire(bin_, nom, (
            "#!/bin/sh\n"
            f'if [ "$MAJ_ECHEC" = "{nom}" ] && ! grep -q "^{nom} " "$MAJ_JOURNAL"; then\n'
            f'  echo "{nom} $* (échec)" >> "$MAJ_JOURNAL"; exit 1\nfi\n'
            f'echo "{nom} $*" >> "$MAJ_JOURNAL"\n'), executable=True)
    monkeypatch.setenv("PATH", f"{bin_}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("MAJ_JOURNAL", str(journal))
    monkeypatch.delenv("MAJ_ECHEC", raising=False)
    monkeypatch.delenv("MAJ_STOP_CODE", raising=False)
    monkeypatch.delenv("HF_TOKEN", raising=False)
    monkeypatch.delenv("MAJ_START_CODE", raising=False)

    source = tmp_path / "source"
    source.mkdir()
    _git(source, "init", "-q", "-b", "main")
    _ecrire(source, ".gitignore", ".venv/\n.env\noutput/\n")
    _ecrire(source, "stop.sh", FAUX_STOP, executable=True)
    _ecrire(source, "start.sh", FAUX_START, executable=True)
    _ecrire(source, "tools/sauvegarder.py", FAUX_SAUVEGARDE)
    _ecrire(source, ".env.example", "MISTRAL_API_KEY=\n# HF_TOKEN=\n")
    _ecrire(source, "compagnon/a.swift", "// 1\n")
    for version in ("v1.3.0", "v1.3.1"):
        _ecrire(source, "VERSION", version)
        _git(source, "add", "-A")
        _git(source, "commit", "-q", "-m", version)
        _git(source, "tag", "-a", version, "-m", version)
    _ecrire(source, "VERSION", "v1.4.0")
    _ecrire(source, ".env.example", "MISTRAL_API_KEY=\n# HF_TOKEN=\nNOUVELLE_CLE=valeur-exemple-secrete\n")
    _ecrire(source, "compagnon/a.swift", "// 2\n")
    _ecrire(source, "tools/mise_a_jour.json",
            '{"format": 1, "versions": {"v1.4.0": ["L\'index se reconstruit au premier démarrage."],'
            ' "v1.3.1": ["déjà passée"]}}')
    _git(source, "add", "-A")
    _git(source, "commit", "-q", "-m", "v1.4.0")
    _git(source, "tag", "-a", "v1.4.0", "-m", "v1.4.0")

    public = tmp_path / "public.git"
    subprocess.run(["git", "clone", "-q", "--bare", str(source), str(public)], check=True)
    inst = tmp_path / "installation"
    subprocess.run(["git", "clone", "-q", str(public), str(inst)], check=True)
    _git(inst, "remote", "set-url", "origin", URL)
    _git(inst, "config", f"url.{public}.insteadOf", URL)
    _git(inst, "checkout", "-q", "v1.3.1")
    (inst / "output").mkdir()

    def journal_lu() -> list[str]:
        return journal.read_text(encoding="utf-8").splitlines()

    def tete() -> str:
        return _git(inst, "describe", "--tags", "--exact-match", "HEAD")

    return inst, journal_lu, tete, tmp_path


def _diar(inst: Path) -> None:
    # Le nom réel qu'écrit uv : normalisé, avec un tiret bas (vu dans un vrai `.venv`).
    (inst / ".venv/lib/python3.11/site-packages/pyannote_audio-4.0.7.dist-info").mkdir(parents=True)


def test_passe_a_la_derniere_version_avec_diarisation_par_defaut(depot, capfd) -> None:
    inst, journal, tete, tmp = depot
    code = maj.principal(["--racine", str(inst), "--vers", str(tmp / "sauvegardes")])
    sortie = capfd.readouterr().out
    assert code == 0
    assert tete() == "v1.4.0"
    assert journal() == [
        "stop.sh ",
        f"sauvegarder sauvegarder --vers {tmp / 'sauvegardes'} --racine {inst.resolve()}",
        "uv sync --locked --group diar",
        "npm --prefix ui ci",
        "start.sh ",
    ]
    assert "App locale → http://127.0.0.1:9200" in sortie       # sortie de start.sh telle quelle
    assert "v1.3.1 → v1.4.0" in sortie


def test_un_start_en_echec_est_dit(depot, monkeypatch, capfd) -> None:
    inst, journal, tete, _ = depot
    monkeypatch.setenv("MAJ_START_CODE", "1")
    assert maj.principal(["--racine", str(inst), "--sans-sauvegarde"]) == 1
    assert "./start.sh a échoué" in capfd.readouterr().err
    assert tete() == "v1.4.0"


def test_deja_a_jour_ne_change_rien(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    _git(inst, "checkout", "-q", "v1.4.0")
    assert maj.principal(["--racine", str(inst)]) == 0
    assert "Déjà à jour" in capfd.readouterr().out
    assert journal() == []


def test_a_blanc_montre_tout_sans_rien_changer(depot, capfd) -> None:
    inst, journal, tete, tmp = depot
    python = inst.resolve() / ".venv/bin/python"   # l'interpréteur que le passage réel prendrait
    python.parent.mkdir(parents=True)
    python.symlink_to(sys.executable)
    assert maj.principal(["--racine", str(inst), "--a-blanc", "--vers", str(tmp / "s")]) == 0
    sortie = capfd.readouterr().out
    assert journal() == [] and tete() == "v1.3.1"
    assert "NOUVELLE_CLE" in sortie and "valeur-exemple-secrete" not in sortie
    assert "Le compagnon a changé" in sortie and "make companion" in sortie
    assert "v1.4.0 : L'index se reconstruit au premier démarrage." in sortie
    assert "déjà passée" not in sortie
    assert "$ uv sync --locked --group diar" in sortie
    assert (f"$ {python} tools/sauvegarder.py sauvegarder --vers {tmp / 's'} --racine {inst.resolve()}"
            in sortie)                         # exactement la commande du passage réel
    assert "l'audit" in sortie


def test_une_branche_n_est_jamais_une_cible(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    assert maj.principal(["--racine", str(inst), "--version", "main"]) == 2
    assert "jamais une branche" in capfd.readouterr().err
    assert journal() == [] and tete() == "v1.3.1"


def test_revenir_en_arriere_demande_une_option(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    assert maj.principal(["--racine", str(inst), "--version", "v1.3.0"]) == 2
    assert "--retour-arriere" in capfd.readouterr().err
    assert journal() == [] and tete() == "v1.3.1"


def test_refuse_une_arborescence_modifiee(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    (inst / "VERSION").write_text("modifié", encoding="utf-8")
    assert maj.principal(["--racine", str(inst)]) == 2
    assert "VERSION" in capfd.readouterr().err
    assert journal() == []


def test_refuse_sans_remote_public(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    _git(inst, "remote", "set-url", "origin", "https://example.invalid/autre.git")
    assert maj.principal(["--racine", str(inst)]) == 2
    assert "nineloop/memoglyph" in capfd.readouterr().err


def test_nomme_les_etiquettes_de_l_ancien_historique_sans_forcer(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    _git(inst, "tag", "-f", "v1.3.0", "v1.4.0")      # étiquette locale qui vise ailleurs
    assert maj.principal(["--racine", str(inst)]) == 2
    err = capfd.readouterr().err
    assert "v1.3.0" in err and "--force" in err
    assert journal() == [] and tete() == "v1.3.1"


def test_refuse_de_desinstaller_la_diarisation_en_silence(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    _diar(inst)
    assert maj.principal(["--racine", str(inst), "--sans-diarisation"]) == 2
    assert "--retirer-diarisation" in capfd.readouterr().err
    assert journal() == []


def test_un_arret_refuse_ne_change_rien(depot, monkeypatch, capfd) -> None:
    inst, journal, tete, _ = depot
    monkeypatch.setenv("MAJ_STOP_CODE", "3")
    assert maj.principal(["--racine", str(inst)]) == 2
    assert "rien n'a été changé" in capfd.readouterr().err
    assert journal() == ["stop.sh "] and tete() == "v1.3.1"


def test_un_echec_apres_le_changement_ramene_la_version_de_depart(depot, monkeypatch, capfd) -> None:
    inst, journal, tete, tmp = depot
    _diar(inst)
    monkeypatch.setenv("MAJ_ECHEC", "npm")
    code = maj.principal(["--racine", str(inst), "--vers", str(tmp / "s")])
    sortie = capfd.readouterr().out
    assert code == 1
    assert tete() == "v1.3.1"
    assert journal()[-3:] == ["npm --prefix ui ci (échec)", "uv sync --locked --group diar",
                              "npm --prefix ui ci"]
    assert f"restaurer {tmp / 's'}/memoglyph-test" in sortie


def test_hf_token_dit_present_ou_absent_sans_valeur(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    maj.principal(["--racine", str(inst), "--a-blanc", "--hors-ligne"])
    assert "HF_TOKEN absent" in capfd.readouterr().out
    (inst / ".env").write_text("HF_TOKEN='hf_valeur_secrete'\n", encoding="utf-8")
    maj.principal(["--racine", str(inst), "--a-blanc", "--hors-ligne"])
    sortie = capfd.readouterr().out
    assert "HF_TOKEN absent" not in sortie and "hf_valeur_secrete" not in sortie


def test_le_compagnon_se_reconstruit_seulement_sur_demande(depot, capfd) -> None:
    inst, journal, tete, _ = depot
    assert maj.principal(["--racine", str(inst), "--sans-sauvegarde", "--compagnon",
                          "--sans-audit", "--sans-demarrage"]) == 0
    assert journal() == ["stop.sh ", "uv sync --locked --group diar",
                         "npm --prefix ui ci --no-audit", "make companion"]
