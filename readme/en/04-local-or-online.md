## Local or online, as chosen

Transcription uses Cohere locally by default, with Whisper available as another local option. Inkling writes local reports. The assistant uses a local MLX model by default, and semantic search uses a local embedding model.

Reports are generated on demand from the meeting. Online report services can include OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter, Groq and services in the OpenAI format through the `compatible` provider. Settings can also enable online transcription through Mistral.

Both can be combined according to the sensitivity of each meeting. A document labelled ultra-confidential goes to no online provider unless its owner allows it for their account. Details, in French: [docs/local-et-en-ligne.md](docs/local-et-en-ligne.md).

There is no telemetry. Usage is recorded locally, and nothing leaves the machine except calls to the providers chosen and, on first use, model downloads from Hugging Face.
