# OpenAI Codex subscription support

The Python OAuth implementation in `GalTransl/CodexAuth.py` and the Codex Responses
adapter in `GalTransl/ModelAPI.py` reference earendil-works/pi commit
`4a5b4a0f05301292954cead3b31c7bfe1b080172`:

- `packages/ai/src/auth/oauth/openai-codex.ts`: browser authorization with PKCE,
  callback URL fallback, token exchange and refresh, and account ID claims.
- `packages/ai/src/api/openai-codex-responses.ts`: Codex endpoint and account
  headers, SSE responses, developer messages and session affinity.

Only the applicable HTTP and OAuth behavior is implemented in Python. Pi's
device-code login, WebSocket transport and optional request compression are not
ported. Credentials belong to GalTransl's user data directory; Pi and Codex CLI
credential files are neither read nor modified. This directory contains upstream
attribution only; there is no loadable plugin.

The upstream MIT license is retained in `LICENSE`.
