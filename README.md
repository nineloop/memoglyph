<!-- Generated file: edit readme/, then run make readme -->
<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/brand/memoglyph-logo-horizontal-sombre.svg">
    <img src="docs/assets/brand/memoglyph-logo-horizontal.svg" alt="Memoglyph" width="420">
  </picture>
</p>

# Memoglyph

*English · [Français](README.fr.md)*

**Meeting transcripts and reports for Apple Silicon Macs, open source and local by default, with citations that can be checked against the audio.**

![The Memoglyph library: projects and recent meetings](docs/assets/screenshots/library.png)
*The library: the meetings of a project.*

<sub>The screenshots show fictional meetings. The [separate demo corpus](docs/corpus-demo.md) uses the AMI Meeting Corpus (University of Edinburgh and the AMI project partners), licensed under [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). See J. Carletta et al., "The AMI Meeting Corpus: A Pre-announcement", *Machine Learning for Multimodal Interaction* (MLMI), 2005.</sub>

## The problem

A meeting leaves decisions, actions and figures that are hard to find again. The recording is long, the summary is short, and nothing links the two.

A summary written by a model can also be wrong without showing it. Checking one claim means finding the passage, then the second of audio where it was said.

Memoglyph turns a recording into a timestamped transcript and a report. The report includes timestamped citations that link to the recording for checking.

## In three steps

### 1. Transcribing a recording

The Transcribe screen accepts audio and video recordings at least three minutes long. Memoglyph transcribes them locally by default and saves the results in the destination project. The default file limit is 2,048 MB.

![The Transcribe screen with transcription settings, a file drop area, the destination project, and the processing steps](docs/assets/screenshots/transcribe.png)
*The Transcribe screen shows the transcription settings, file drop area, destination and progress.*

### 2. Read

The transcript shows the waveform, timestamps and speaker labels. If speaker separation fails, the meeting shows “Voices to redo” and the transcript stays available.

![A meeting transcript with speakers, waveform and timestamps](docs/assets/screenshots/meeting-transcript.png)
*A meeting: transcript with speakers, waveform and timestamps.*

### 3. Check

The report is generated on demand from the meeting. Depending on the type of meeting, it lists decisions, actions and open questions. Its statements carry timestamped citations. A citation opens the audio at the quoted moment.

![A meeting report whose statements carry timestamped citations](docs/assets/screenshots/report-citations.png)
*A report whose statements carry timestamped citations; a click plays the audio at that moment.*

## Local or online, as chosen

Transcription uses Cohere locally by default, with Whisper available as another local option. Inkling writes local reports. The assistant uses a local MLX model by default, and semantic search uses a local embedding model.

Reports are generated on demand from the meeting. Online report services can include OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter, Groq and services in the OpenAI format through the `compatible` provider. Settings can also enable online transcription through Mistral.

Both can be combined according to the sensitivity of each meeting. A document labelled ultra-confidential goes to no online provider unless its owner allows it for their account. Details, in French: [docs/local-et-en-ligne.md](docs/local-et-en-ligne.md).

There is no telemetry. Usage is recorded locally, and nothing leaves the machine except calls to the providers chosen and, on first use, model downloads from Hugging Face.

## Five commands to start

The requirements are a Mac with Apple Silicon and Homebrew, Python 3.11 with [uv](https://docs.astral.sh/uv/), Node.js 20.19+ or 22.12+, and `ffmpeg`. The commands run from a clone of the repository.

```bash
brew install uv ffmpeg
uv sync --locked --group diar
npm --prefix ui ci
cp .env.example .env
./start.sh
```

The app opens at [http://127.0.0.1:8770](http://127.0.0.1:8770). If that port is taken, `./start.sh` picks the next free pair and prints the address. Hugging Face models are stored in the Hugging Face cache on first use.

The app stops with `./stop.sh`; a running job makes it refuse and name the job, and `--forcer` stops it anyway.

In a clone that has `./update.sh`, the script stops Memoglyph, makes a backup, installs dependencies for the latest published version and restarts. `./update.sh --a-blanc` shows the plan. The first update from v1.3.1 or from a source archive is explained in [docs/installation.md](docs/installation.md), in French.

On first launch, `./start.sh` prints a one-time installation code. The app then shows a single screen to create the administrator account, and the administrator creates the other accounts.

A library created before accounts existed is handed to an account with `./memoglyph attribuer-bibliotheque <username>`, run before creating any new document with that account. The steps are in [docs/comptes-et-partage.md](docs/comptes-et-partage.md), in French.

## At a glance

- **Self-hosted and open source.** Apache-2.0. It runs on a Mac, for one person or a small team, with one account per person.
- **No bot in the call.** A recording is dropped on the Transcribe screen, or the menu bar companion (beta, macOS only) records a Zoom, Teams or browser call from the Mac.
- **Reports with citations.** Decisions, actions and open questions, according to the type of meeting. Citations link to the transcript for review.
- **Plain files.** Transcripts and reports are Markdown files. The search index is derived from them and can be rebuilt.
- **Search and questions.** Keyword and semantic search across meetings, and an Assistant that answers from them.
- **Ready for agents.** A read-only MCP server, scoped to one account.

## Further reading

The documents below are in French, like the codebase and most technical docs.

- [Companion](docs/compagnon-capture.md): the menu bar app that records a call and sends it to Memoglyph, in beta and for macOS only.
- [Accounts and sign-in](docs/comptes-et-partage.md): sign-in, accounts, handing a library over to an account, and the protections of the API.
- [MCP for agents](docs/mcp.md): a read-only server scoped to one account.
- [Speaker separation](docs/installation.md#séparation-des-voix-et-signatures-vocales) covers model access and the Hugging Face token.
- [Backup](docs/sauvegarde.md): what a full backup covers, and how to restore it.
- [All documents](docs/README.md): features, configuration, architecture and limits.

## Limits

- Citations are landmarks for checking, not proofs. The check confirms that a quote is in the transcript at the stated timestamp, but the transcript itself can be wrong.
- An amount with decimals can lose its decimal point in transcription ("1250" for "twelve fifty"), and the text alone does not show it.
- Speaker separation needs a Hugging Face token and access to the pyannote model.
- Memoglyph is designed for, and tested on, a Mac with Apple Silicon.
- The companion is in beta.
- Memoglyph works on a recording, after the meeting, with no live transcript during the call.
- It runs from a clone of the repository, with no packaged installer.

## Development and license

```bash
make hooks
make check
```

`make check` runs the lock check, Ruff, the Python and UI tests, the lint and the build. Contribution and security notes are in [CONTRIBUTING.md](CONTRIBUTING.md) and [SECURITY.md](SECURITY.md); development details, in French, are in [docs/developpement.md](docs/developpement.md).

The code is under the Apache-2.0 license ([LICENSE](LICENSE), [NOTICE](NOTICE)). Models keep their own licenses. The Memoglyph name and logo are not covered by that license; the brand files are described in [docs/assets/brand/](docs/assets/brand/README.md).

Version v1.4.0.
