# Local ou en ligne

Ce qui reste sur le Mac par défaut, ce qui peut partir vers un fournisseur en ligne, et ce qui ne part jamais sans autorisation. Les citations et leurs limites sont dans [limites.md](limites.md) ; les réglages dans [configuration.md](configuration.md).

## Le réglage de départ : tout en local

L’écran Transcrire et le compagnon utilisent par défaut Cohere en local. Whisper est un autre choix dans **Réglages → Services**. Depuis la réunion, **Rédiger** permet de choisir **En local** pour écrire avec Inkling. L’Assistant local utilise `Qwen3-4B-Instruct` via MLX. La séparation des voix est demandée avec pyannote à chaque transcription locale (voir [installation.md](installation.md)). Le paquet `pyannote.audio` envoie par défaut des statistiques d'usage à son éditeur, et Memoglyph les désactive avant chaque chargement de modèle (la variable `PYANNOTE_METRICS_ENABLED` est forcée à `false`). La recherche sémantique utilise toujours un modèle d'embeddings local : aucun texte n'est envoyé à un fournisseur pour la vectoriser.

## Les fournisseurs en ligne, facultatifs

Les fournisseurs historiques en ligne restent configurables pour les comptes rendus et les faits de la réunion : **Mistral**, **OpenAI**, **Anthropic** (Claude), puis **OpenRouter** et **Groq** (décrits plus bas). L'Assistant de l'interface répond en local par défaut. Les clients de l'API peuvent encore choisir explicitement un fournisseur pour l'Assistant ou envoyer de l'audio à Mistral en demandant son moteur de transcription.

**OVHcloud AI Endpoints** est proposé dans Rédiger et Régénérer après configuration de `OVH_CHAT_MODEL` et du jeton `OVH_AI_ENDPOINTS_ACCESS_TOKEN` dans `.env`. Le modèle doit être choisi explicitement. Les mêmes règles de confidentialité et de confirmation que pour les autres comptes rendus en ligne s’appliquent.

Un envoi à un fournisseur en ligne demande un choix explicite dans **Réglages → Services** ou au moment de l'envoi. Dans Services, passer la transcription ou l'Assistant en ligne demande une confirmation. Pour la transcription, le choix Mistral envoie l'audio des dépôts et des captures du compagnon. Si la clé manque ou que le propriétaire de la destination n'autorise pas l'envoi, le moteur local par défaut prend le relais. L'Assistant en ligne envoie la question et des extraits des transcripts. Pour les comptes rendus, le réglage propose un service dans **Rédiger**, où le choix et la confirmation se font pour chaque demande. Les faits de la réunion sont désactivés par défaut. Si cette fonction est activée, le choix du fournisseur se fait au moment de l'envoi.

- **Mistral** : les comptes rendus utilisent `ministral-14b-2512`, que le palier par défaut de Mistral sert (`mistral-small` y a un quota nul). L'Assistant emploie le même modèle si Mistral est choisi dans Réglages ou par l'API. Voxtral transcrit une réunion de plus de 50 minutes en tranches qui se recouvrent, envoyées au rythme de la limite audio du palier par défaut (3 600 secondes d'audio par minute) ; les horodatages sont recalés sur la réunion entière et les locuteurs raccordés d'une tranche à l'autre.
- **Anthropic** : les comptes rendus utilisent Claude Haiku 5.5, les faits de la réunion Claude Sonnet 5.5. L'Assistant emploie Haiku si Anthropic est choisi dans Réglages ou par l'API.

## OpenRouter et Groq : deux services en ligne, sous leur nom

**OpenRouter** et **Groq** sont deux services en ligne que l'on peut ajouter. Chacun apparaît sous son nom, dans les choix de fournisseur (rédiger ou régénérer un compte rendu, relancer les faits) ; ils ne s'affichent jamais comme un serveur local ou comme un cloud privé, et plusieurs peuvent être prêts à la fois. Un fournisseur n'est proposé que lorsque sa clé et son modèle sont renseignés dans `.env` (`OPENROUTER_API_KEY` et `MEMOGLYPH_OPENROUTER_MODEL`, `GROQ_API_KEY` et `MEMOGLYPH_GROQ_MODEL`, voir [configuration.md](configuration.md)). Après avoir ajouté ou changé une clé dans `.env`, redémarrer l'instance. Aucun modèle n'est imposé par le code : c'est vous qui choisissez, et l'adresse de chaque service est fixe. Chaque requête envoyée à OpenRouter demande en plus un effort de raisonnement faible (`reasoning.effort`, un paramètre que le service documente), pour qu'un modèle de raisonnement laisse de la place au texte visible ; ce que ce paramètre change pour un modèle donné n'est pas garanti. Groq ne reçoit rien de plus, et aucun en-tête d'attribution n'est ajouté.

Ils suivent la règle des fournisseurs en ligne : un document ultra-confidentiel n'y part pas sans l'autorisation de son propriétaire, et la règle est relue avant chaque appel.

**Modèles gratuits.** Un modèle que le service marque lui-même comme gratuit (chez OpenRouter, un identifiant qui finit par `:free`, ou le routeur `openrouter/free`) reçoit, par défaut, les documents « public · normal » et « confidentiel », jamais un document ultra-confidentiel : celui-ci est refusé, même si son propriétaire a autorisé le cloud, avec un message qui le dit. La page de collecte de données d'OpenRouter, citée plus bas, indique que les réglages d'entraînement des fournisseurs sont séparés pour les modèles gratuits et pour les modèles payants. Chez Groq, aucun modèle n'est marqué gratuit par le service : la règle ne s'y applique pas. Cette règle est un choix de protection par défaut, réglable. **Quota quotidien.** Selon la documentation d'OpenRouter ([limites](https://openrouter.ai/docs/api_reference/limits), lue le 4 novembre 2026), les modèles gratuits sont limités à 20 requêtes par minute, et à 50 requêtes par jour pour un compte qui a acheté moins de 10 crédits (1000 par jour à partir de 10 crédits). Pour un compte rendu, OpenRouter et Groq peuvent réessayer la génération jusqu’à deux fois quand le service renvoie un quota. La pause respecte le délai annoncé, avec un maximum de 60 secondes et un délai par défaut de 20 secondes. L’attente totale d’un traitement est plafonnée à 5 minutes. Si le quota persiste, la génération échoue avec le code de quota et le fournisseur choisi reste le même. Les relances des faits et le profilage utilisent aussi les pauses de quota. L’Assistant n’attend jamais. L’usage enregistre les appels refusés avec leur code, par exemple 429, sans inclure le corps de la réponse du service.

**Ce que disent les services de leurs données.** Les pages ci-dessous sont citées telles quelles, sans jugement ; la politique en vigueur est celle qu'elles publient.

- OpenRouter, [collecte de données](https://openrouter.ai/docs/guides/privacy/data-collection) et [journalisation par les fournisseurs](https://openrouter.ai/docs/guides/privacy/provider-logging) : ces pages indiquent qu'OpenRouter ne stocke pas les invites ni les réponses sauf activation explicite, que les métadonnées des requêtes sont stockées, et que les réglages d'entraînement sont séparés pour les modèles payants et gratuits. Les pages lues ne donnent pas le libellé exact de l'interrupteur du compte pour les modèles gratuits ; la politique de confidentialité complète est à [openrouter.ai/privacy](https://openrouter.ai/privacy).
- Groq, [Your Data in GroqCloud](https://console.groq.com/docs/your-data) : cette page indique que, par défaut, Groq ne conserve pas les données des requêtes d'inférence, avec des exceptions qu'elle liste, et qu'une option de rétention nulle peut être activée. La page lue ne précise pas ce qu'il en est de l'entraînement sur les données des clients ; la politique de confidentialité de Groq est à [groq.com/privacy-policy](https://groq.com/privacy-policy).

## Ce qui ne part pas : l'ultra-confidentiel

Un document étiqueté **ultra-confidentiel** ne part vers aucun fournisseur en ligne par défaut : la transcription, le compte rendu, les faits et les extraits de l'Assistant restent locaux. Chaque compte peut autoriser le cloud pour ses propres documents ultra-confidentiels dans **Confidentialité** (inactif par défaut, confirmé à l'activation, effectif aussitôt à la désactivation). Ce réglage n'ouvre rien pour les documents partagés ni pour un autre compte, et chaque envoi autorisé est consigné sans contenu (voir [SECURITY.md](../SECURITY.md)).

**Réglages retenus.** Dans Transcrire, « Retenir comme réglages par défaut » enregistre la langue et la sensibilité pour le compte. Un ancien réglage des locuteurs ne change plus les demandes de Transcrire ou du compagnon. Le fournisseur déjà retenu pour « Rédiger » et « Régénérer » est conservé. Si ce fournisseur est absent ou indisponible, ces panneaux proposent le modèle local. L'Assistant relit son propre choix à chaque question et revient au modèle local si le service est indisponible. Les trois choix de services restent enregistrés lorsqu'une langue ou une sensibilité est retenue. Une sensibilité n'est retenue que si elle est plus stricte que celle de l'instance, et un réglage retenu ne peut jamais abaisser la sensibilité d'un document. Un fournisseur en ligne retenu reste refusé pour un document ultra-confidentiel sans l'autorisation de son propriétaire.

## Un serveur de modèle auto-hébergé

Un serveur de modèle hébergé par l'utilisateur (MLX, ou un serveur compatible OpenAI comme Ollama, LM Studio ou vLLM, réglé dans `.env`) ne compte comme local que sur l'adresse de bouclage de cette machine. Sur tout autre hôte, il s'affiche **Cloud privé** et suit les règles du cloud, ultra-confidentiel compris.

## Une sensibilité par réunion

Chaque réunion porte une seule sensibilité, relue avant chaque appel en ligne. **Confidentiel** est une étiquette pour les personnes : elle n'oriente rien d'elle-même, et c'est l'humain qui décide de ce qui part où.

---

[Retour au README](../README.fr.md)
