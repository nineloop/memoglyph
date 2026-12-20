## Local ou en ligne, au choix

Cohere transcrit en local par défaut. Whisper est un autre choix local. Inkling rédige les comptes rendus en local. L’Assistant utilise un modèle MLX local par défaut et la recherche sémantique utilise un modèle d’embeddings local.

Le compte rendu se génère à la demande depuis la réunion. Parmi les services en ligne figurent OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter, Groq et les services au format OpenAI via le fournisseur `compatible`. Les réglages permettent aussi d’activer la transcription en ligne avec Mistral.

Les deux se combinent selon la sensibilité de chaque réunion. Un document étiqueté ultra-confidentiel ne part vers aucun fournisseur en ligne, sauf si son propriétaire l'autorise pour son compte. Détails : [docs/local-et-en-ligne.md](docs/local-et-en-ligne.md).

Il n'y a aucune télémétrie. L'usage est noté en local, et rien ne quitte la machine, sauf les appels aux fournisseurs choisis et, au premier usage, les téléchargements de modèles depuis Hugging Face.
