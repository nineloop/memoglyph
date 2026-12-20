#!/usr/bin/env bash
#
# Met à jour Memoglyph vers une version publiée (docs/installation.md, « Mettre à jour »).
#   ./update.sh                    # dernière version publiée
#   ./update.sh --a-blanc          # montre ce qui serait fait, sans rien changer
#   ./update.sh --help             # toutes les options
#
# `git checkout` remplace tools/mettre_a_jour.py pendant le passage : on en exécute une
# COPIE, avec un interpréteur Python 3.11 hors du .venv, que `uv sync` réécrit : sans
# `--system`, `uv python find` rend justement `.venv/bin/python` depuis la racine.
set -euo pipefail
cd "$(dirname "$0")"

if ! command -v uv >/dev/null 2>&1; then
  echo "❌ uv est introuvable : voir docs/installation.md."
  exit 2
fi
PYTHON="$(uv python find --system 3.11 2>/dev/null || true)"
if [ -z "$PYTHON" ]; then
  echo "❌ Aucun Python 3.11 trouvé par uv (uv python find --system 3.11) : voir docs/installation.md."
  exit 2
fi
COPIE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/memoglyph-update.XXXXXX")"
cp tools/mettre_a_jour.py "$COPIE_DIR/mettre_a_jour.py"
exec "$PYTHON" -I "$COPIE_DIR/mettre_a_jour.py" --racine "$PWD" "$@"
