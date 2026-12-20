from __future__ import annotations

import subprocess
import sys
import threading
from pathlib import Path

from api import file_processus
from api.file_attente import Depot, FileAttente, OptionsCompteRendu


def _processus_factice(monkeypatch, instructions: str):
    reel = subprocess.Popen
    enfants = []

    def lancer(args, **options):
        code = "import json, os, sys, time\nfd = int(sys.argv[1])\n"
        code += 'def signaler(**payload):\n os.write(fd, (json.dumps(payload) + "\\n").encode())\n'
        enfant = reel([sys.executable, "-c", code + instructions, args[-1]], **options)
        enfants.append(enfant)
        return enfant

    monkeypatch.setattr(file_processus.subprocess, "Popen", lancer)
    return enfants


def _prendre(file: FileAttente):
    file.deposer(Depot(
        id="000000000001", compte_id="alice", titre="Compte rendu", plan=["extraction"],
        options=OptionsCompteRendu(document_id="X", nom_transcript="a.md", fournisseur="mlx"),
    ))
    traitement = file.prendre()
    assert traitement is not None
    return traitement


def test_le_delai_sans_progres_arrete_et_recolte_le_processus(tmp_path: Path, monkeypatch) -> None:
    file = FileAttente(tmp_path / "file.sqlite")
    enfants = _processus_factice(monkeypatch, 'signaler(type="progress", progress=0.1)\ntime.sleep(30)\n')
    maintenant = [0.0]

    def publier(_evenement):
        maintenant[0] += file_processus.INACTIVITE_MAX_S
        return False

    with (tmp_path / "verrou").open("wb") as verrou:
        issue = file_processus.executer(file.base, _prendre(file), None, verrou.fileno(), publier,
                                       threading.Event(), horloge=lambda: maintenant[0])
    assert issue.etat == "bloque" and issue.code == "job.progress.timeout"
    assert len(enfants) == 1 and enfants[0].poll() is not None


def test_une_etape_qui_avance_peut_durer_plus_que_le_delai(tmp_path: Path, monkeypatch) -> None:
    file = FileAttente(tmp_path / "file.sqlite")
    _processus_factice(monkeypatch, 'signaler(type="progress", progress=0.1)\n'
                                  'signaler(type="progress", progress=0.2)\n'
                                  'signaler(type="done")\n')
    maintenant = [0.0]

    def publier(_evenement):
        maintenant[0] += 10 * 60
        return True

    with (tmp_path / "verrou").open("wb") as verrou:
        issue = file_processus.executer(file.base, _prendre(file), None, verrou.fileno(), publier,
                                       threading.Event(), horloge=lambda: maintenant[0])
    assert issue.etat == "termine"
    assert maintenant[0] > file_processus.INACTIVITE_MAX_S


def test_le_guetteur_du_parent_ne_retarde_pas_une_fin_normale(tmp_path: Path, monkeypatch) -> None:
    file = FileAttente(tmp_path / "file.sqlite")
    enfants = _processus_factice(monkeypatch, '''
import threading
from api.traitement_enfant import _surveiller_parent
sys.stdin.readline()
threading.Thread(target=_surveiller_parent, daemon=True).start()
time.sleep(0.05)
signaler(type="done")
''')
    with (tmp_path / "verrou").open("wb") as verrou:
        issue = file_processus.executer(file.base, _prendre(file), None, verrou.fileno(), lambda _e: False,
                                       threading.Event())
    assert issue.etat == "termine"
    assert enfants[0].returncode == 0
