# OpenRouter for hosted transcription, only when named

A Run can send its audio to a speech-to-text model on OpenRouter, because the Linux server has no Metal GPU for `mlx-whisper`. It happens only with `-m openrouter` or `-m openrouter/<author>/<model>`; the default stays local, and a machine without Metal gives an error instead of switching to the cloud. OpenRouter puts many models behind one request format and one key, so changing the model is a different name rather than new code. The default is `moondream/parakeet-ultra`, chosen for its price by a probe on 2026-12-27 (see `.scratch/openrouter/spec.md`); it replaced `microsoft/mai-transcribe-2.5`, which makes fewer errors, knows more languages and costs $0.10 per hour of audio instead of $0.06.

## Considered Options

- `faster-whisper` on the server's CPU: keeps audio on the machine, but is several times slower, and Whisper large-v3 made about twice the errors of the hosted models in the Russian probe.
- Only zero-retention providers (`provider.zdr`): safer for private recordings. The user chose no restriction, so naming the cloud model is the whole consent.
- A direct account with one speech-to-text vendor: ties the code to that vendor's API.

## Consequences

- Audio of a cloud Run, including paid content and private conversations, reaches OpenRouter and a provider that may keep it. The README must say so.
- Models must return word times, because chunks are joined and segments built from them.
