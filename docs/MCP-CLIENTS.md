# Using the EV Intelligence MCP server from any client

The MCP server exposes the knowledge base as read-only tools. MCP is an open protocol: any client that supports it can use the tools, with any model the client offers. The platform does not depend on one model vendor (decision D-02, revised 2026-12-04), and none of the tools needs a model on the platform side.

This guide complements `docs/EV-KB-MCP.md` (tool catalog, written in Polish and Claude-oriented) and `docs/DEPLOY.md`.

## Connection options

| Mode | When to use | Needs |
|---|---|---|
| stdio | Work from a clone of this repository, no hosting, confidential use (`ev_compare`, `ev_confidential_check` exist only here) | Python and the `mcp` package, a clone of the repository |
| Streamable HTTP | The shared internal server | Company network or VPN (the shared server is reachable only through the internal load balancer), the server address and an access token |

The shared server listens on `/mcp` and accepts the token as `Authorization: Bearer <token>` or in the path (`/<token>/mcp`). Prefer the header: a token in a URL ends up in client logs.

Because the shared server is internal, browser-based connectors run by a vendor in the cloud cannot reach it. Use a client that runs on your machine (console or IDE), which connects from inside the network.

## Client configuration

The syntax below was checked against the clients' documentation on 2026-12-04. Client features change; if a key is rejected, check the client documentation first.

### Claude Code

```bash
claude mcp add --transport stdio ev-intelligence -- python3 /path/to/ev-intelligence/tools/ev_kb_mcp.py
claude mcp add --transport http ev-intelligence https://<internal-address>/mcp --header "Authorization: Bearer <token>"
```

### Gemini CLI

In `settings.json`, object `mcpServers`. Streamable HTTP uses `httpUrl` with optional `headers`; stdio uses `command` and `args`. Transport is chosen by the property you set.

```json
{
  "mcpServers": {
    "ev-intelligence-remote": {
      "httpUrl": "https://<internal-address>/mcp",
      "headers": { "Authorization": "Bearer <token>" }
    },
    "ev-intelligence-local": {
      "command": "python3",
      "args": ["/path/to/ev-intelligence/tools/ev_kb_mcp.py"]
    }
  }
}
```

### Codex CLI

In `config.toml`, table `mcp_servers.<id>`. Streamable HTTP uses `url`; the token is read from an environment variable with `bearer_token_env_var`; stdio uses `command` and `args`.

```toml
[mcp_servers.ev-intelligence-remote]
url = "https://<internal-address>/mcp"
bearer_token_env_var = "EV_KB_TOKEN"

[mcp_servers.ev-intelligence-local]
command = "python3"
args = ["/path/to/ev-intelligence/tools/ev_kb_mcp.py"]
```

### Claude Desktop and Claude Code behind the company Claude apps gateway

In the company setup, Claude Code and Claude Desktop sign in through the Claude apps gateway with Okta (Confluence: "How-to: Connect to Claude apps gateway"). The gateway is reachable only from the Fortinet VPN or the Warsaw office network. Two consequences for MCP:

- **Claude Desktop:** the sign-in has no claude.ai account behind it, so the page *Customize > Connectors* stays empty and cannot be used to add servers. Add the server under *Developer > Local MCP servers* instead (a local stdio server, stored in `claude_desktop_config.json`). For this tool that means the stdio command from the examples above, from a clone of the repository.
- **Claude Code:** gateway sign-in is configured in the user settings file (`forceLoginMethod` and `forceLoginGatewayUrl`, from Claude Code 2.1.295). It concerns the model connection only; MCP servers are added as shown in the Claude Code section above.
### Other clients (IDE plugins, other consoles, your own code)

Any client that supports MCP over stdio or Streamable HTTP with custom headers works. Give it either the command `python3 tools/ev_kb_mcp.py` (stdio) or the URL `https://<internal-address>/mcp` plus the header `Authorization: Bearer <token>`.

## Working well with different models

- Tools have strict JSON schemas, short descriptions and bounded results, so weaker tool-calling models can use them. The platform keeps the tool list small and groups tools by permission boundary (see `03-mcp-and-agent.md`).
- Every result carries provenance (source id, version, locator). A client should cite it. A result with `unavailable` means the answer depends on a standard that is not available in this base (paid or blocked); say so instead of filling the gap from memory.
- Models differ in how well they choose and chain tools. The evaluation set (`evals/`) is meant to be run against more than one model; results should be recorded per model.
- No tool writes to the CPMS. Tools that change platform state (starting an audit, recording a review) are marked in their annotations and need a role.

## Checking a connection

`tests/test_mcp_clients.py` runs two different clients against the server with no model on either side: the official
MCP SDK over stdio and plain JSON-RPC over Streamable HTTP (standard library only, bearer token). Both must list the
same tools (the HTTP server leaves out only the local tools) and get the same results for the same calls. Checking the
tools with several models is plan F5-20 and needs the owner's consent to the cost (D-10).

1. Ask the client to list the server's tools. A healthy server lists the `ev_*` tools.
2. Call `ev_route` with a task such as "start a remote transaction with OCPP 2.0.1" and check that the result names a skill.
3. Call `ev_message` with `name: Reset`, `protocol: ocpp-2.0.1` and check that fields and statuses come back with source tags.
