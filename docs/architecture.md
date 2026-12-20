# Architecture et données

Organisation du code, des fichiers et des données.

`POST /api/transcript/{name}/report/jobs` met la rédaction en file. Inkling écrit les comptes rendus en local.

```mermaid
flowchart TD
    subgraph UI ["Interface Utilisateur (React + Vite)"]
        Nav["Navigation : Réunions, Transcrire, Assistant et Recherche"]
        Timeline["Étapes du traitement et progression SSE"]
        Player["Lecteur audio synchronisé aux timestamps"]
    end

    subgraph API ["Serveur API (FastAPI)"]
        Router["Router REST & Tâches de fond (/api/transcribe, /api/library)"]
        JobSupervisor["Superviseur de jobs & événements SSE"]
    end

    subgraph Core ["Pipeline de Traitement Local (Python Core)"]
        AudioPrep["FFmpeg : Normalisation PCM 16kHz mono"]
        STTEngine["Transcription : Cohere par défaut, Whisper en option"]
        DiarEngine["Diarisation : pyannote (community-1) & Registre d'empreintes vocales"]
        LLMProfile["Profilage : Résumé + Détection de genre LLM (MLX · Mistral · OpenAI · Anthropic · OpenRouter · Groq)"]
        LLMReport["Compte rendu structuré à la demande"]
    end

    subgraph Storage ["Source de Vérité & Indexation"]
        MDStore["Fichiers Markdown (output/Projet/*.md)"]
        TrashDir["Corbeille de secours (.trash/)"]
        SQLiteDB[("Base SQLite : FTS5 + sqlite-vec")]
    end

    UI -->|HTTP REST & SSE Stream| API
    API --> Core
    AudioPrep --> STTEngine
    STTEngine --> DiarEngine
    DiarEngine --> LLMProfile
    LLMProfile --> MDStore
    MDStore -->|Transcript source| LLMReport
    LLMReport -->|Compte rendu| MDStore
    MDStore -.->|"library.reindex()"| SQLiteDB
    MDStore --> TrashDir
```

- `core/` contient le pipeline et la logique métier indépendants de l'UI.
- `api/` expose les jobs, la progression SSE et les ressources de la bibliothèque.
- `ui/` contient l'application React et son proxy de développement.
- `output/` contient les données personnelles et n'est jamais versionné.
- `index.db` est dérivé de `output/` et peut être reconstruit.

---

[Retour au README](../README.fr.md)
