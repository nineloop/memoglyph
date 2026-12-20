<!-- Fichier généré : modifier readme/, puis make readme -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/memoglyph-logo-horizontal-sombre.svg">
    <img src="docs/assets/brand/memoglyph-logo-horizontal.svg" alt="Memoglyph" width="420">
  </picture>
</p>

# Memoglyph

*[English](README.md) · Français*

**Transcripts et comptes rendus de réunion open source pour Mac Apple Silicon, en local par défaut, avec des citations vérifiables dans l'audio.**

![La bibliothèque de Memoglyph : projets et réunions récentes](docs/assets/screenshots/library-fr.png)
*La bibliothèque : les réunions d'un projet.*

<sub>Les captures montrent des réunions fictives. Le [corpus de démonstration présenté à part](docs/corpus-demo.md) utilise l'AMI Meeting Corpus (University of Edinburgh et partenaires du projet AMI), sous licence [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Voir J. Carletta et al., « The AMI Meeting Corpus: A Pre-announcement », *Machine Learning for Multimodal Interaction* (MLMI), 2005.</sub>

## Le problème

Une réunion laisse des décisions, des actions et des chiffres difficiles à retrouver. L'enregistrement est long, le résumé est court, et rien ne relie les deux.

Un résumé écrit par un modèle peut aussi se tromper sans que cela se voie. Vérifier une affirmation suppose de retrouver le passage, puis la seconde d'audio où elle a été dite.

Memoglyph transforme un enregistrement en transcript horodaté et en compte rendu. Le compte rendu donne des citations horodatées pour retrouver les passages dans l’audio et les vérifier.

## En trois gestes

### 1. Transcrire un enregistrement

L’écran Transcrire accepte les fichiers audio et vidéo d’au moins trois minutes. Memoglyph les transcrit en local par défaut et range les résultats dans le projet de destination. La limite par défaut est de 2 048 Mo.

![L’écran Transcrire avec les réglages de transcription, la zone de dépôt, le projet de destination et les étapes du traitement](docs/assets/screenshots/transcribe-fr.png)
*L’écran Transcrire réunit les réglages de transcription, le dépôt du fichier, sa destination et le suivi.*

### 2. Lire

Le transcript montre la frise d'onde, les horodatages et les locuteurs. Si la séparation échoue, la réunion indique « Voix à refaire » et le transcript reste disponible.

![Le transcript d'une réunion, avec locuteurs, frise d'onde et horodatages](docs/assets/screenshots/meeting-transcript-fr.png)
*Une réunion : transcript avec locuteurs, frise d'onde et horodatages.*

### 3. Vérifier

Le compte rendu se rédige à la demande depuis la réunion. Selon le type de réunion, il liste des décisions, des actions et des questions ouvertes. Les affirmations portent des citations horodatées. Un clic sur une citation lance l'écoute à l'instant cité.

![Un compte rendu dont les affirmations portent des citations horodatées](docs/assets/screenshots/report-citations-fr.png)
*Un compte rendu dont les affirmations portent des citations horodatées ; un clic joue l'audio à cet instant.*

## Local ou en ligne, au choix

Cohere transcrit en local par défaut. Whisper est un autre choix local. Inkling rédige les comptes rendus en local. L’Assistant utilise un modèle MLX local par défaut et la recherche sémantique utilise un modèle d’embeddings local.

Le compte rendu se génère à la demande depuis la réunion. Parmi les services en ligne figurent OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter, Groq et les services au format OpenAI via le fournisseur `compatible`. Les réglages permettent aussi d’activer la transcription en ligne avec Mistral.

Les deux se combinent selon la sensibilité de chaque réunion. Un document étiqueté ultra-confidentiel ne part vers aucun fournisseur en ligne, sauf si son propriétaire l'autorise pour son compte. Détails : [docs/local-et-en-ligne.md](docs/local-et-en-ligne.md).

Il n'y a aucune télémétrie. L'usage est noté en local, et rien ne quitte la machine, sauf les appels aux fournisseurs choisis et, au premier usage, les téléchargements de modèles depuis Hugging Face.

## Démarrer en cinq commandes

Les prérequis sont un Mac Apple Silicon avec Homebrew, Python 3.11 avec [uv](https://docs.astral.sh/uv/), Node.js 20.19+ ou 22.12+, et `ffmpeg`. Ces commandes se lancent depuis un clone du dépôt.

```bash
brew install uv ffmpeg
uv sync --locked --group diar
npm --prefix ui ci
cp .env.example .env
./start.sh
```

L'application s'ouvre sur [http://127.0.0.1:8770](http://127.0.0.1:8770). Si ce port est pris, `./start.sh` choisit la paire libre suivante et affiche l'adresse. Les modèles Hugging Face se téléchargent dans le cache Hugging Face au premier usage.

L'ensemble s'arrête avec `./stop.sh` ; pendant un traitement, l'arrêt est refusé et nomme le traitement, et `--forcer` l'arrête malgré tout.

Dans un clone qui possède `./update.sh`, le script arrête Memoglyph, sauvegarde les données, installe les dépendances de la dernière version publiée et relance l’application. `./update.sh --a-blanc` affiche le plan. Le premier passage depuis la v1.3.1 ou depuis une archive est décrit dans [docs/installation.md](docs/installation.md).

Au premier lancement, `./start.sh` affiche un code d'installation à usage unique. L'application montre alors un seul écran, pour créer le compte administrateur, et l'administrateur crée les autres comptes.

Une bibliothèque créée avant les comptes s'attribue à un compte par `./memoglyph attribuer-bibliotheque <identifiant>`, à lancer avant de créer le moindre document avec ce compte. La marche à suivre est dans [docs/comptes-et-partage.md](docs/comptes-et-partage.md).

## En bref

- **Open source et auto-hébergé.** Licence Apache-2.0. Il tourne sur un Mac, pour une personne ou une petite équipe, avec un compte par personne.
- **Pas de robot dans l'appel.** Un enregistrement se dépose dans Transcrire, ou le compagnon de barre de menus (bêta, macOS seulement) enregistre un appel Zoom, Teams ou navigateur depuis le Mac.
- **Des comptes rendus avec citations.** Décisions, actions et questions ouvertes, selon le type de réunion. Les citations renvoient au transcript pour vérification.
- **Des fichiers simples.** Transcripts et comptes rendus sont des fichiers Markdown. L'index de recherche en est dérivé et se reconstruit.
- **Chercher et interroger.** Recherche par mots et par le sens dans les réunions, et un Assistant qui répond à partir d'elles.
- **Prêt pour les agents.** Un serveur MCP en lecture seule, borné à un compte.

## Aller plus loin

- [Compagnon](docs/compagnon-capture.md) : l'application de barre de menus qui enregistre un appel et l'envoie à Memoglyph, en bêta et pour macOS seulement.
- [Comptes et connexion](docs/comptes-et-partage.md) : connexion, comptes, attribution d'une bibliothèque à un compte et protections de l'API.
- [MCP pour les agents](docs/mcp.md) : un serveur en lecture seule, borné à un compte.
- Le guide de [séparation des voix](docs/installation.md#séparation-des-voix-et-signatures-vocales) décrit l'accès au modèle et le jeton Hugging Face.
- [Sauvegarde](docs/sauvegarde.md) : ce que couvre une sauvegarde complète, et la restauration.
- [Tous les documents](docs/README.md) : fonctionnalités, configuration, architecture et limites.

## Limites

- Les citations sont des repères pour vérifier, pas des preuves. Le contrôle confirme qu'un extrait figure dans le transcript à l'horodatage annoncé, mais le transcript lui-même peut se tromper.
- Un montant à décimales peut perdre sa virgule à la transcription (« 1250 » pour « douze cinquante »), et le texte seul ne le montre pas.
- La séparation des voix demande un jeton Hugging Face et l'accès au modèle pyannote.
- Memoglyph est conçu pour un Mac Apple Silicon et testé dessus.
- Le compagnon est en bêta.
- Memoglyph travaille sur un enregistrement, après la réunion, sans transcription en direct pendant l'appel.
- Il se lance depuis un clone du dépôt, sans installeur.

## Développer et licence

```bash
make hooks
make check
```

`make check` lance la vérification du verrou, Ruff, les tests Python et de l'interface, le lint et le build. Les règles de contribution et de sécurité sont dans [CONTRIBUTING.md](CONTRIBUTING.md) et [SECURITY.md](SECURITY.md) ; le détail du développement est dans [docs/developpement.md](docs/developpement.md).

Le code est sous licence Apache-2.0 ([LICENSE](LICENSE), [NOTICE](NOTICE)). Les modèles gardent leurs propres licences. Le nom et le logo Memoglyph ne sont pas couverts par cette licence ; les fichiers de la marque sont décrits dans [docs/assets/brand/](docs/assets/brand/README.md).

Version v1.4.0.
