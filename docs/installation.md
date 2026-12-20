# Installation et démarrage

Prérequis, démarrage, arrêt et relance, mise à jour, mode réseau local, modèles et diarisation.

## Démarrage rapide

### Prérequis

- macOS sur Apple Silicon ;
- Python 3.11 et [uv](https://docs.astral.sh/uv/) ;
- Node.js 20.19+ ou 22.12+ ;
- `ffmpeg` ;
- `mlx-lm` pour les fonctions LLM locales (Apple Silicon), installé par `uv sync` ;
- `MISTRAL_API_KEY` (optionnel) pour les fonctions cloud Mistral.

```bash
brew install uv ffmpeg
uv sync --locked --group diar
npm --prefix ui ci
cp .env.example .env
./start.sh
```

Après une mise à jour du dépôt, relancer `npm --prefix ui ci` : sinon les dépendances installées de l'interface gardent leurs versions précédentes.

L'application indique l'adresse retenue, normalement
[http://127.0.0.1:8770](http://127.0.0.1:8770). Si ces ports sont occupés, le
script choisit automatiquement la paire libre suivante.

## Installer depuis une archive Git

Pour une installation sans dépôt Git, choisis une version publiée dont l'archive
contient `REVISION`. Depuis la page de cette version sur GitHub, télécharge
l'archive **Source code (tar.gz)** et extrais-la avec `tar -xzf` dans un dossier
neuf. Depuis un clone du dépôt public qui possède déjà le tag de la version, tu
peux aussi créer et extraire l'archive comme suit.

```bash
version=vX.Y.Z  # Remplace par le tag publié
dossier="memoglyph-$version"
archive="$PWD/$dossier.tar"
git -C /chemin/vers/le/clone archive --format=tar --output="$archive" "$version" &&
  mkdir "$dossier" &&
  tar -xf "$archive" -C "$dossier"
```

À la racine du dossier extrait, vérifie le lien `REVISION` et le SHA du commit.
La commande affiche les 40 caractères du SHA lorsque les deux sont présents.

```bash
test "$(readlink REVISION)" = tools/source-revision &&
  grep -Ex '[0-9a-f]{40}' REVISION
```

Suis ensuite les étapes du [démarrage rapide](#démarrage-rapide) dans ce dossier.
Après une première transcription, compare `pipeline.code.revision` dans
l'en-tête YAML du fichier Markdown au SHA affiché ci-dessus. Une copie de clone
privée de son `.git`, ou une extraction qui casse le lien `REVISION` (par exemple
avec certains outils ZIP), donne `unknown`.

## Premier démarrage, arrêt et relance

```bash
./stop.sh     # Arrêter la stack
./restart.sh  # Redémarrer la stack (stop + start)
```

Le premier démarrage, et le premier après une mise à jour qui change l'index, peut
prendre plusieurs minutes sur une grande bibliothèque : l'API reconstruit son index
avant de répondre, et `./start.sh` l'attend (900 s au plus, réglable par
`MEMOGLYPH_ATTENTE_S`). Une API qui s'arrête pendant son démarrage est signalée tout
de suite, avec la fin de son journal.

Pendant un traitement (transcription, faits, voix, archives), `./stop.sh` et
`./restart.sh` refusent d'arrêter et le nomment. Le même contrôle couvre les comptes
rendus en cours. `./stop.sh --forcer`
(ou `./restart.sh --forcer`) arrête quand même. Au redémarrage, la file conserve les
dépôts en attente. Un traitement de la file interrompu apparaît dans « À reprendre ».
Le choix « Relancer » utilise le fichier gardé et les étapes déjà écrites.
`./stop.sh` n'arrête que les serveurs lancés depuis son propre
dossier : une autre racine Memoglyph sur la même machine continue de tourner.

## Mettre à jour

Depuis la racine d'un clone Git du dépôt public, sur une version publiée :

```bash
./update.sh --a-blanc   # montre ce qui serait fait, sans rien changer
./update.sh             # passe à la dernière version publiée
```

Le script lit la version en place et refuse de continuer si des fichiers du dépôt sont
modifiés. Il arrête l'instance par `./stop.sh` (refusé pendant un traitement, comme
d'habitude ; `--forcer` est transmis), puis sauvegarde par `tools/sauvegarder.py` dans
`~/Sauvegardes` (`--vers` pour un autre dossier, `--sans-sauvegarde` pour s'en passer). Il
passe ensuite à la dernière étiquette publiée (`git fetch --tags`, `git checkout`), ou à celle de
`--version vX.Y.Z`, et réinstalle les dépendances avec `uv sync --locked --group diar` et
`npm --prefix ui ci`. Il relance enfin par `./start.sh`, qui attend que l'application réponde
et affiche son adresse, puis dit « ancienne version → nouvelle version ».

- Il ne fait jamais de `git pull` et ne touche ni à la branche locale `main`, ni à `.env`. Il
  nomme les clés ajoutées à `.env.example`, sans valeur, à reporter dans `.env` si besoin.
- La diarisation est installée par défaut. `--sans-diarisation` s'en passe ; si elle est déjà
  installée, il faut aussi `--retirer-diarisation`, car `uv sync` la désinstallerait. Le script
  signale un `HF_TOKEN` absent de `.env`, sans jamais en afficher la valeur.
- Le script ne reconstruit le compagnon qu'avec `--compagnon`, et seulement s'il a changé.
  Tu peux aussi le [reconstruire directement](#reconstruire-le-compagnon).
- Revenir à une version plus ancienne demande `--retour-arriere`.
- Une étape qui échoue après le changement de version ramène la version de départ et affiche
  la commande de restauration de la sauvegarde, sans la lancer.
- Réseau : GitHub (`git fetch`), PyPI (`uv sync`, lourd avec la diarisation), le registre npm
  et son audit (`npm ci` ; `--sans-audit` pour l'éviter). `./update.sh --help` liste les options.

**Une installation Git d’avant ce script** (v1.3.1 ou plus ancienne) se met à jour une fois à la
main. Remplace `vX.Y.Z` par la version publiée et `origin` par le remote du dépôt public si son nom diffère.
L’outil de la nouvelle version sauvegarde les anciens envois avant le premier démarrage.

```bash
./stop.sh &&
git fetch --tags origin &&
git checkout vX.Y.Z &&
python3 tools/sauvegarder.py sauvegarder --vers ~/Sauvegardes &&
uv sync --locked --group diar &&
npm --prefix ui ci &&
./start.sh
```

Au premier démarrage depuis la v1.3.1, Memoglyph crée la file SQLite sans modifier les réunions
ni les comptes rendus et sans relancer de traitement.
Un envoi retrouvé dont le compte est identifiable apparaît dans « À reprendre ». « Relancer »
repart du fichier conservé pour une transcription locale avec Whisper et des horodatages.
Le fichier repris occupe deux fois sa place sur disque tant que l’original reste dans `.cache/uploads/`.
Si le propriétaire est indéterminé, le fichier reste dans `.cache/uploads/`. La personne qui
gère l’installation peut rendre le fichier à son propriétaire pour un nouvel envoi.

Si `git fetch --tags` refuse une étiquette qui diffère d’une étiquette locale, conserve ce dossier et suis la procédure depuis une archive. Elle sauvegarde les données de l’ancien dossier avant de lancer la nouvelle version.

### Depuis une archive

Dans l'ancien dossier, arrête Memoglyph.

```bash
./stop.sh
```

Extrais la nouvelle version dans un dossier neuf et
[vérifie son lien `REVISION`](#installer-depuis-une-archive-git). Depuis le nouveau dossier,
sauvegarde l’ancienne installation. L’outil de la nouvelle version inclut les envois
interrompus de la v1.3.1.

```bash
python3 tools/sauvegarder.py sauvegarder --racine /chemin/vers/ancienne-installation --vers ~/Sauvegardes
```

Note le chemin affiché et utilise-le pour restaurer la sauvegarde dans le nouveau dossier.

```bash
python3 tools/sauvegarder.py restaurer "$HOME/Sauvegardes/memoglyph-AAAA-MM-JJ-HHhMMSS"
```

La restauration reprend `output/` (réunions, projets et audio archivé),
`auth.db` (comptes et accès), `index.db` (index et registre des voix), `usage.db`
(suivi d'usage et de coût), `file.sqlite` et `traitements/` (file, fichiers reçus
et points de reprise). La sauvegarde exclut `.env`. Si l'ancien dossier a
un `.env`, reprends-le séparément après la restauration avec
`cp -p /chemin/vers/ancienne-installation/.env .env`.

Installe les dépendances dans le nouveau dossier, puis démarre Memoglyph.

```bash
uv sync --locked --group diar &&
  npm --prefix ui ci &&
  ./start.sh
```

Conserve l'ancien dossier et sa sauvegarde. Pour revenir en arrière, arrête
la nouvelle version et relance l'ancien dossier avec `./start.sh`. Les données
créées depuis la mise à jour restent dans le nouveau dossier.

## Reconstruire le compagnon

Il faut macOS 14.4 ou plus récent et les outils en ligne de commande de Xcode.
Quitte le compagnon depuis son menu, puis lance cette commande à la racine du
dossier Memoglyph mis à jour.

```bash
make companion
```

La commande compile et signe le compagnon localement. Elle installe
`Memoglyph compagnon.app` dans `/Applications`, ou dans `~/Applications` si
`/Applications` n'est pas accessible en écriture. Ouvre le paquet indiqué par la
commande.

Au premier enregistrement d'un appel, autorise **Memoglyph compagnon** à accéder
au micro et au son des applications. Les deux autorisations se trouvent dans
**Réglages Système > Confidentialité et sécurité**.

- **Microphone** pour ta voix pendant l'appel.
- **Enregistrement de l'écran et de l'audio du système**, section audio du
  système, pour le son des applications.

Une reconstruction avec la signature ad hoc peut faire redemander ces deux
autorisations. Accorde les autorisations demandées, puis relance l'enregistrement.

## Mode réseau local

Pour ouvrir Memoglyph depuis un téléphone ou un autre ordinateur connecté au
même réseau local :

```bash
./start.sh --lan
```

Le script affiche l'adresse à ouvrir, par exemple `http://192.168.1.20:8770`,
et le nom Bonjour `http://<mac>.local:8770` — plus stable que l'IP, qui change
au bail DHCP. Seul Vite écoute sur le réseau ; FastAPI reste sur `127.0.0.1` et
les appels `/api` passent par le proxy du frontend. Le pare-feu macOS peut
demander d'autoriser Node à recevoir des connexions.

En mode LAN, Vite accepte les accès par IP et par nom `.local`. Pour un autre
nom d'hôte (DNS d'entreprise), l'ajouter via `MEMOGLYPH_ALLOWED_HOSTS`
(liste séparée par des virgules). Hors mode LAN, ce réglage n'a aucun effet.

> **Attention :** en mode LAN, les autres appareils voient l'écran de connexion,
> mais le trafic circule en HTTP, sans chiffrement. Ne pas l'activer sur un Wi-Fi
> public ou non maîtrisé, et arrêter la stack après usage avec `./stop.sh`.

## Premier usage : modèles

Le premier usage télécharge les poids de Cohere depuis Hugging Face, ou ceux de Whisper si ce choix est retenu. L’Assistant utilise Qwen via MLX et la recherche par le sens utilise un modèle d’embeddings local.

```bash
# Le modèle MLX se télécharge au premier usage : mlx-community/Qwen3-4B-Instruct-2507-4bit
# Faits de la réunion (ECL) : expérimentaux, désactivés par défaut ; MEMOGLYPH_FAITS=1 les active.
# Seulement alors, en local : ibm-granite/granite-4.2-8b-q4-mlx (4,9 Go), à télécharger
# une fois (hf download ibm-granite/granite-4.2-8b-q4-mlx) ; absent, l'ECL le signale et retombe
# sur le modèle ci-dessus
```

Le compte rendu local utilise Inkling. `uv sync --locked --group diar` installe `mlx-vlm` et `llguidance`. Le modèle `lmstudio-community/Inkling-2-Mini-MLX-4bit` doit être présent dans le cache Hugging Face. Il peut être ajouté avec `hf download lmstudio-community/Inkling-2-Mini-MLX-4bit`.

<a name="diarisation-et-signatures-vocales"></a>

## Séparation des voix et signatures vocales

Memoglyph demande la séparation des voix à chaque transcription dans Transcrire
et dans le compagnon. Le groupe `diar` installe pyannote. La séparation nécessite
un `HF_TOKEN` dans `.env` et l'acceptation des conditions du modèle indiquées dans
[.env.example](../.env.example). Les modèles vont dans le cache Hugging Face
(`~/.cache/huggingface/hub` par défaut), hors du projet. Le jeton reste nécessaire
quand le modèle est déjà en cache.

```bash
uv sync --locked --group diar
```

Cette commande conserve pyannote lors d'une mise à jour des dépendances.
Transcrire indique les prérequis manquants avant le dépôt. Si la séparation
échoue, la réunion affiche « Voix à refaire » et permet de demander un compte rendu.

---

[Retour au README](../README.fr.md)
