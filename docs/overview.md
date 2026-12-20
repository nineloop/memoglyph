# Memoglyph overview

This page describes the current release. The detailed documents are in French, listed in [docs/README.md](README.md).

## What is Memoglyph?

An open-source app for meeting transcripts and reports. It turns an audio or video recording into a timestamped transcript and a report. It runs on a Mac with Apple Silicon, under the Apache-2.0 license.

## Does it send meetings to the cloud?

By default, Cohere transcribes locally and Inkling writes the reports. Whisper is available as another local transcription option. Semantic search runs locally, and the Assistant defaults to a local model. An online provider is used only if it is chosen. There is no telemetry. Nothing leaves the machine except calls to the chosen providers and, on first use, model downloads from Hugging Face.

## How can a report be checked against the recording?

Timestamped citations link to the recording. The transcript or the timestamp can be wrong, so the linked audio is where the passage can be checked.

## Does a bot join the call?

No. A recording is dropped on the Transcribe screen, or the menu bar companion records a call from the Mac. The companion is in beta and runs on macOS only.

## Does it show a live transcript?

No. Memoglyph works on a recording, after the meeting.

## Does it run on Windows or Linux?

It is designed for, and tested on, a Mac with Apple Silicon.

## Can it identify speakers?

Memoglyph attempts to separate speakers as part of transcription. Local speaker
separation needs a separate installation and a Hugging Face token. If separation
is unavailable or fails, the transcript stays readable. You can retry from the
meeting while the original recording or its lossless copy is still available.

## Can a team use it?

Yes. It has accounts. Each account sees its own projects, and the administrator creates the accounts.

## How are confidential meetings handled?

Each meeting carries one sensitivity label. A document labelled ultra-confidential goes to no online provider unless its owner allows it for their own account.

## Which online providers can be added?

OVHcloud AI Endpoints, Mistral, OpenAI, Anthropic, OpenRouter, Groq and services in the OpenAI format through the `compatible` provider can be configured. Adding a file uses local transcription by default. Open the meeting to request a report. API clients can still explicitly select Voxtral for transcription.

A model that the service marks as free (for OpenRouter, an identifier ending in `:free`, or the `openrouter/free` router) never receives an ultra-confidential document, even when the owner has allowed online providers. Free models also have daily quotas, described in [local-et-en-ligne.md](local-et-en-ligne.md).

## Where is the data?

Transcripts and reports are Markdown files. The SQLite index is derived from them and can be rebuilt.

## Can an AI agent read the meetings?

Yes, through a read-only MCP server, scoped to one account.

## How is it installed?

From a clone of the repository: see [Five commands to start](../README.md#five-commands-to-start). There is no packaged installer.
