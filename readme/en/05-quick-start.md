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
