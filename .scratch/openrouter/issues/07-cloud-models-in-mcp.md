# 07: Cloud models in the MCP server

**What to build:** An agent can name a Cloud model in the `transcribe` tool. See the spec's MCP server.

**Blocked by:** 04

**Status:** ready-for-agent

- [x] `model` accepts the same names as the CLI, and a wrong name gives the same message. The default stays `turbo`.
- [x] The tool description says that `openrouter` uploads the audio to OpenRouter, costs money, and is to be used only when the user asked for it.
- [x] The key reaches the child through the environment, never through its arguments or the log, checked by a test.
- [x] A missing key, or a local model on a machine that can't run it, comes back as the tool's error text.
- [x] README says where to set the key for the MCP server.
