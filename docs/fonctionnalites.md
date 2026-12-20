# Fonctionnalités

Ce que fait Memoglyph, l'état du projet, les exemples d'usage et le parcours produit.

## Ce qui fonctionne

Memoglyph transforme localement un fichier audio ou vidéo en un espace de travail
Markdown : transcription horodatée, locuteurs, comptes-rendus, recherche et
questions sur un corpus de réunions.

Le moteur est optimisé pour Apple Silicon. **Aucun service cloud n'est
nécessaire** : en mode local — le défaut — l'audio, les transcriptions et les
index restent sur la machine. Cinq fournisseurs cloud optionnels existent pour
les comptes-rendus et les faits de la réunion (**Mistral**, **OpenAI**,
**Anthropic**, Claude, **OpenRouter** et **Groq**). Avec Anthropic, le
compte rendu passe par Claude Haiku 5.5 et les faits par Claude Sonnet 5.5.
Le fournisseur choisi reçoit le texte nécessaire à la demande. La recherche par le sens utilise toujours un modèle local. La transcription et l'Assistant fonctionnent en local par défaut. **Réglages → Services** permet de choisir l'envoi de l'audio à Mistral ou les réponses de l'Assistant en ligne. L'Assistant en ligne envoie la question et des extraits de transcripts. Pour les comptes rendus et les faits de la réunion, le choix d'un fournisseur en ligne se fait au moment de l'envoi. Les faits sont désactivés par défaut.

> **État du projet.** L'application est utilisable pour transcrire,
> classer et rechercher. La chaîne structurée génère les comptes rendus locaux et
> en ligne avec un gabarit adapté à la réunion et signale les citations à vérifier.
> Un clic sur `[source]` positionne la lecture audio à l'instant cité. Une citation
> est un repère pour vérifier, car la transcription elle-même peut se tromper et une
> citation n'*implique* pas forcément l'affirmation : les juges automatiques actuels
> n'ont pas été retenus pour le vérifier. Une **étiquette de sensibilité** à trois
> niveaux est portée par chaque document ; par défaut, un document **ultra-confidentiel**
> ne part vers aucun fournisseur cloud (transcription, compte-rendu, faits, Assistant),
> sauf si son propriétaire l'autorise pour ses propres documents. Voir
> [l’architecture](architecture.md) pour l’organisation du code.

- Transcription locale avec Cohere par défaut, en langue détectée ou imposée. Whisper `large-v3-turbo` est un autre choix dans Services. Whisper détecte la langue sur la parole, sans le silence ni le bruit du début, et la langue retenue dans le compte sert de dernier recours (voir [limites](limites.md)). Un choix confirmé dans Réglages permet d'envoyer l'audio à Mistral pour les dépôts et les captures du compagnon. Le moteur local par défaut prend le relais si la clé Mistral manque ou si le propriétaire n'autorise pas cet envoi. Les clients de l'API peuvent encore demander Voxtral en choisissant explicitement le moteur Mistral. Au-delà de 50 minutes, Voxtral transcrit en tranches qui se recouvrent de 30 s, envoyées au rythme de la limite audio du palier par défaut de Mistral (3 600 s d'audio par minute) ; les horodatages sont recalés sur la réunion entière et les locuteurs raccordés d'une tranche à l'autre par leur temps de parole commun dans le recouvrement.
- Séparation des voix à chaque transcription avec pyannote (local, modèle `speaker-diarization-community-1`) et identification vocale entre réunions. L'API prend aussi en charge la diarisation native de Voxtral et permet de désactiver la séparation explicitement.
- **Compte rendu à la demande** depuis la réunion. « Rédiger » permet de choisir le fournisseur et de créer de nouvelles versions depuis le même transcript. Un point d'entrée unique (`report.generate_report`) sert **tous** les fournisseurs. L'ancien point d'entrée `make_report` reste disponible dans le module.
- **API de rédaction**. `POST /api/transcript/{name}/report/jobs?view_scope=…` renvoie un `job_id`. Le suivi passe par `GET /api/jobs/{job_id}` ou `GET /api/jobs/{job_id}/events`. L’ancienne route synchrone `POST /api/transcript/{name}/report` est retirée.
- **Plusieurs fournisseurs LLM, un seul contrat** pour le compte rendu structuré. Rédiger propose Inkling en local et les services configurés, dont Mistral, OpenAI, Anthropic, OVHcloud AI Endpoints, OpenRouter et Groq. L’application détermine **par capacité** (`llm.est_local`) si le modèle est local et applique le budget de contexte local aux modèles concernés.
- **Suivi de la transcription** avec les étapes de préparation, transcription, séparation des voix et finalisation.
- **Gabarits interrogatifs par genre** (`projet`, `steerco`, `interview`, `entretien_embauche`, `internal_briefing`, `town_hall`, `keynote`, `webinar`, `analyse_sportive`, `generique`) avec droit à l'abstention déterministe (*"S'il n'y en a aucun, réponds « aucun »"*).
- Projets isolés, avec une boîte **Non classé** lorsque aucun projet n'est sélectionné.
- **Bibliothèque** organisée par réunion et lecteur audio synchronisé avec les balises d'horodatage.
- **Archivage unitaire** depuis le lecteur de document ou l'Espace Réunion vers la Corbeille.
- Recherche **hybride** : plein-texte FTS5 et sémantique (`sqlite-vec`) fusionnés par Reciprocal Rank Fusion.
- Assistant RAG local par défaut dans l'interface, borné au projet courant ou explicitement étendu à tous. Le modèle local est servi par `mlx_lm.server`. Un choix confirmé dans Réglages permet une réponse en ligne. Les clients de l'API peuvent encore choisir explicitement un fournisseur.
- Comptes rendus Markdown via Inkling en local ou un service configuré (OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter ou Groq), avec des citations à vérifier contre l'audio et des réserves de qualité visibles.
- **Étiquette de sensibilité** par réunion (`standard` / `confidential` / `ultra_confidential`), changée en une action pour toutes ses versions — par défaut, un document `ultra_confidential` ne part vers aucun fournisseur cloud : transcription, compte-rendu, faits et extraits de l'Assistant restent locaux. Chaque compte peut autoriser le cloud pour SES documents ultra-confidentiels dans **Confidentialité** (inactif par défaut, confirmé à l'activation, effectif aussitôt à la désactivation) ; le réglage n'ouvre rien pour ce qui est partagé ni pour un autre compte, et chaque envoi autorisé est consigné sans contenu (voir [SECURITY.md](../SECURITY.md)). Une réunion porte une seule sensibilité ; une valeur inconnue est refusée (422), et la sensibilité est relue avant chaque appel cloud. **Confidentiel** est une étiquette pour les personnes : elle n'oriente rien d'elle-même, c'est l'humain qui décide de ce qui part où.
- **Cloud privé** : un serveur de modèle que vous hébergez (MLX, ou un « Serveur compatible OpenAI » comme Ollama, LM Studio ou vLLM, réglé par `.env`) ne compte comme local que sur la boucle locale de cette machine. Sur un autre hôte, il s'affiche « Cloud privé » et suit les règles du cloud, ultra-confidentiel compris.
- **Suivi d'usage & coût IA (FinOps)** : suivi local par exécution dans un magasin séparé `usage.db`, **usage & coût par document** dans l'onglet Information et **tableau de bord Usage** borné projet avec drill-down forensique. Le coût local est estimé (hypothèse), le coût cloud suit des tarifs ratifiés et datés.
- **Serveur MCP en lecture seule** pour les agents (`./memoglyph mcp <identifiant>`) : projets, réunions, recherche, comptes rendus et, s'ils sont activés, faits de la réunion, bornés à un compte ; l'ultra-confidentiel du compte seulement s'il autorise le cloud pour lui ([docs/mcp.md](mcp.md)).
- **Interface bilingue FR/EN** : détection de la langue du navigateur et bascule manuelle persistée (catalogue maison, sans dépendance i18n).
- Détection des doublons, Corbeille restaurable, purge vérifiée et maintenance des index.
- Archives d'écoute et FLAC fidèle à l'entrée des modèles pour retraitement.

Les fichiers `.md` sont la source de vérité. L’index des documents est reconstructible. Les bases SQLite contiennent aussi des données à sauvegarder, dont le registre des voix, les comptes et la file de traitements.

## Exemples d'usage (Use Cases)

Memoglyph adapte automatiquement la structure du compte-rendu au genre de la réunion grâce à des gabarits interrogatifs ciblés :

- 📁 **Réunion de Projet / Sync d'équipe (`projet`)** : Extrait les décisions adoptées, les engagements individuels attribués (*qui fait quoi*), les jalons/dates limites annoncés, les questions ouvertes et les blocages/dépendances.
- 📊 **Comité de Pilotage (`steerco`)** : Synthétise l'état d'avancement, les écarts de planning/budget, les arbitrages rendus, les alertes majeures et les demandes d'approbation soumises.
- 🎙️ **Interview & Podcast (`interview`)** : Identifie les thèses de la personne interrogée, les faits notables, les annonces et les conseils/recommandations partagés.
- ⚙️ **Briefing Opérationnel (`internal_briefing`)** : Clarifie les consignes terrain, les contraintes, les cas particuliers et le point de contact/canal d'escalade référent.
- 🏛️ **Réunion Plénière / Town Hall (`town_hall`)** : Présente les orientations stratégiques, les réponses apportées aux questions des collaborateurs et les rendez-vous à venir.
- 🎓 **Webinaire ou Keynote (`webinar`, `keynote`)** : Restitue la démonstration, les arguments clés, les données présentées et la session de Q&A.

## Parcours produit

1. Choisir un projet actif ou conserver **Non classé**.
2. Déposer un fichier audio ou vidéo dans **Transcrire** ou enregistrer un appel avec le compagnon. Si la séparation échoue, la réunion affiche « Voix à refaire ». Le transcript et « Rédiger » restent disponibles.
3. Suivre la transcription. Le traitement se termine après la publication du transcript.
4. Ouvrir la réunion dans la **Bibliothèque** pour relire le transcript, écouter l'audio et, si besoin, demander un compte rendu avec **Rédiger**.
5. Utiliser **Recherche** ou **Assistant** pour interroger le corpus en langage naturel.
6. Archiver unitairement un transcript ou un compte-rendu depuis le lecteur vers la **Maintenance → Corbeille** pour restauration ou purge définitive.

## En bref

- **Vérifiable** : chaque affirmation cite son horodatage ; une unité dont un chiffre est absent de la parole, à 30 secondes de cet horodatage, est écartée.
- **Local par défaut**. Cohere transcrit et Inkling rédige sur Apple Silicon. Mistral, OpenAI, Anthropic, OpenRouter, Groq ou un serveur auto-hébergé compatible OpenAI, seulement si vous les choisissez.
- **Pour vous, ou pour une petite équipe, auto-hébergé** : des comptes, un espace privé chacun, un partage en lecture seule.
- **Niveaux de confidentialité** : une réunion ultra-confidentielle n'est jamais envoyée à un modèle cloud, sauf si son propriétaire l'autorise.
- **Prêt pour les agents** : un serveur MCP en lecture seule, borné à un compte.
- **Aucune télémétrie** : l'usage est noté en local ; rien ne part ailleurs qu'aux fournisseurs choisis et, au premier usage, aux téléchargements de modèles depuis Hugging Face.

---

[Retour au README](../README.fr.md)
