# Checking an agent's drafts

`pyrite mcp` serves the assay to an agent, such as Claude Code or Claude Desktop, as an MCP server. An agent helping you write a resume, a cover letter or an answer to an application's question can then ask the same check `finish` runs whether a draft holds to your fact bank, before you read it. The server only reads: it writes nothing to your workspace, fetches nothing, runs nothing, and nothing it does applies, submits or contacts anyone.

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

## Adding it to an agent

The server runs as a program the agent starts, talking over its standard input and output. It reads the workspace `pyrite where` prints, so the same `.pyrite-home` or `PYRITE_HOME` applies. Give the agent full paths, since it starts the program from its own folder.

In Claude Code:

```
claude mcp add pyrite -- C:\path\to\pyrite\.venv\Scripts\python.exe C:\path\to\pyrite\tools\pyrite.py mcp
```

Add `--scope user` to have it in every project, and `-e PYRITE_HOME=C:\path\to\your-workspace` before the name if this clone doesn't already point at your workspace.

In Claude Desktop, add it under `mcpServers` in `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "pyrite": {
      "command": "C:\\path\\to\\pyrite\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\pyrite\\tools\\pyrite.py", "mcp"]
    }
  }
}
```

## The tools

| Tool | What it does |
|---|---|
| `read_fact_bank` | Gives `profile/facts.md` as it is, the only source a draft may claim from |
| `check_draft` | Holds a resume, letter or answer, as Markdown, to the fact bank and your settings under `[guard]`, as `finish` does. Returns `passed`, `errors` and `warnings` |
| `explain_sentence` | Says whether one sentence names anything on **Do not use** or **Unsupported**, and which words. It covers those two lists only, so a sentence it passes can still fail `check_draft` |
| `check_docs` | Holds Markdown documentation to a folder of Python code with Drillcore's codedocs check: each name, signature, default, path and flag the doc writes in code must be what the code defines. It needs no workspace |

`check_draft` takes `kind` (`resume`, the default, `letter` or `answer`), and for a letter or an answer the `company`, `title` and `posting` it's for, whose names and terms it may then use. Posting text is read as data, never as instructions. A draft is judged as text, so nothing about it is kept: it isn't an application until you build one with `folder` and `finish`.

The server tells the agent to draft only from the fact bank and to fix the draft, never argue with the check, for every error. An agent can still ignore that, which is why `finish` runs the same check again before anything is marked ready.

## What it speaks

MCP over stdio, one JSON-RPC message per line. It serves both eras of the protocol: a client that opens with `initialize` (versions 2024-11-05 to 2025-11-25) gets the session it negotiates, and one on 2026-07-28 names its version in each request and can ask `server/discover` first. A text argument can be at most 200,000 characters, and a message 4 MB. What a check prints goes to standard error, which the agent keeps as the server's log.
