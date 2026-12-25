# Checking an agent's drafts

`pyrite mcp` serves the assay to an agent, such as Claude Code or Claude Desktop, as an MCP server. An agent helping you write a resume, a cover letter or an answer to an application's question can read your fact bank and run the assay's gates on a draft before you read it. The server only reads: it writes nothing to your workspace, fetches nothing, runs nothing, and nothing it does applies, submits or contacts anyone.

Commands use the Windows path `.venv/Scripts/python.exe`. Elsewhere, it's `.venv/bin/python`.

## Adding it to an agent

The server is a program the agent starts and talks to over its standard input and output. It reads the workspace `pyrite where` prints, so the same `.pyrite-home` or `PYRITE_HOME` applies. Give the agent full paths, since it starts the program from its own folder.

In Claude Code, every option goes between the name and the `--`:

```
claude mcp add pyrite --scope user -e PYRITE_HOME=C:\path\to\your-workspace -- C:\path\to\pyrite\.venv\Scripts\python.exe C:\path\to\pyrite\tools\pyrite.py mcp
```

Leave out `--scope user` to add it to the current project only, and `-e PYRITE_HOME=…` if this clone already points at your workspace. Anything after `--` goes to Pyrite, so an option put there is passed to `pyrite mcp`, and the server won't start. On a Mac or Linux the program is `/path/to/pyrite/.venv/bin/python`.

In Claude Desktop, open **Settings › Developer › Edit Config**, which opens `claude_desktop_config.json`, and add the server under `mcpServers`:

```json
{
  "mcpServers": {
    "pyrite": {
      "command": "C:\\path\\to\\pyrite\\.venv\\Scripts\\python.exe",
      "args": ["C:\\path\\to\\pyrite\\tools\\pyrite.py", "mcp"],
      "env": {"PYRITE_HOME": "C:\\path\\to\\your-workspace"}
    }
  }
}
```

Restart Claude Desktop to load it. Leave out `env` if this clone already points at your workspace. With no workspace set, every tool reads the fictional example, and each result says so.

## The tools

| Tool | What it does |
|---|---|
| `read_fact_bank` | Gives `profile/facts.md` as it is, the only source a draft may claim from |
| `check_draft` | Holds a resume, letter or answer, as Markdown, to the fact bank and your settings under `[guard]`, with the same gates `finish` runs on a folder. Returns `passed`, `errors` and `warnings` |
| `explain_sentence` | Says whether one sentence names anything on **Do not use** or **Unsupported**, and which words. It covers those two lists only, so a sentence it passes can still fail `check_draft` |
| `check_docs` | Holds Markdown documentation to a folder of Python code with [Drillcore](https://github.com/3DTHNeal/drillcore)'s `codedocs` check: each name, signature, default, path and flag the doc writes in code must be what the code defines. It needs no workspace |

`check_draft` takes `kind` (`resume`, the default, `letter` or `answer`), and for a letter or an answer the `company`, `title` and `posting` it's for, whose names and terms it may then use, and the job's `location`, so that a line saying you live near it or can move there passes. Posting text is read as data, never as instructions. A draft is judged as text, so nothing about it is kept: it isn't an application until you build one with `folder` and `finish`. A folder brings a few warnings text can't, such as a built document older than its draft, so `finish` can still say more.

A draft can be at most 30,000 characters, several times a long resume: the assay's time grows with the square of a draft's length, and a draft far longer would hold the server up for minutes. A posting can be 200,000 characters, and a whole message 4 MB. At most 200 errors and 200 warnings come back, with a line saying how many more there were.

`check_docs` reads only folders inside the one the agent started the server in, which for Claude Code is the project it's working in. A folder named from there, such as `tools`, works too. A folder anywhere else, or on another computer, is refused before it's read, so the tool can't be used to read the settings or keys in some other folder's code back out. It parses the code and runs none of it, so it can't say whether the code does what the doc says. It also reads a name written with empty brackets, as `load()`, as a call with no arguments, so prose that only names a function that way fails when the function needs some.

The server tells the agent to draft only from the fact bank, to fix the draft for every error rather than argue with the check, and to read the warnings, since a letter that names the wrong employer is a warning, not an error. An agent can still ignore all of that, which is why `finish` runs the same gates again before anything is marked ready.

## What it speaks

MCP over stdio, one JSON-RPC message per line. It serves both eras of the protocol: a client that opens with `initialize` (versions 2024-11-05 to 2025-11-25) gets the session it negotiates, and one on 2026-07-28 names its version in each request and can ask `server/discover` first. It answers one request at a time, in order, so a cancelled request still finishes and its reply is still sent. What a check prints goes to standard error, which the agent keeps as the server's log.
