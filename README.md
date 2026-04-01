# Agent Heartbeat ❤️

An MCP server that gives AI agents a persistent idle loop — a heartbeat that fires every N seconds and asks:

> "Is there anything worth doing right now?"

Each pulse can inject live context (prices, files, APIs, system stats) before prompting, then spawns a real Claude Code sub-agent that can take action — not just answer.

---

## How it works

```
[Heartbeat Timer] → [Run context_cmd] → [Build prompt] → [claude -p "..."] → [Log result]
     ↑                                                                              |
     └──────────────────────── repeat every interval_secs ────────────────────────┘
```

---

## Setup

```bash
pip install -r requirements.txt
```

Add to your MCP client config (`~/.claude/claude_desktop_config.json` or equivalent):

```json
{
  "mcpServers": {
    "heartbeat": {
      "command": "python",
      "args": ["D:/Agent Heartbeat/server.py"]
    }
  }
}
```

---

## Quickstart

```
# Start a basic heartbeat — fires every 60 seconds
heartbeat_register("my-watch", interval_secs=60, prompt="Is there anything worth doing right now?")

# With live ERG price context injected each pulse
heartbeat_register(
  "ergo-watch",
  interval_secs=120,
  prompt="Check the ERG price. If it moved more than 5% since yesterday, draft a tweet.",
  context_cmd="bash examples/context_ergo_price.sh"
)

# Check what fired
heartbeat_peek("abc12345")

# Read the log
heartbeat_log(last_n=10)

# Stop it
heartbeat_stop("abc12345")
```

---

## Tools

| Tool | Description |
|------|-------------|
| `heartbeat_register(name, interval_secs, prompt, context_cmd?)` | Start a heartbeat. Returns `heartbeat_id`. |
| `heartbeat_list()` | List all heartbeats and their status. |
| `heartbeat_peek(heartbeat_id)` | Read the last pulse result. |
| `heartbeat_fire_now(heartbeat_id)` | Manually trigger a pulse immediately. |
| `heartbeat_update(heartbeat_id, ...)` | Change interval/prompt/context without stopping. |
| `heartbeat_stop(heartbeat_id)` | Pause a heartbeat. |
| `heartbeat_delete(heartbeat_id)` | Remove permanently. |
| `heartbeat_log(heartbeat_id?, last_n?)` | Read the pulse log. |

---

## Context fetchers

Drop shell scripts in `examples/` (or anywhere) and pass the path as `context_cmd`. The script's stdout gets prepended to the prompt each pulse.

Included examples:
- `context_ergo_price.sh` — current ERG price + 24h change
- `context_system_health.sh` — CPU, memory, disk
- `context_custom_template.sh` — blank template

---

## Use cases

- **Price alerts** — watch ERG/BTC and act when thresholds are crossed
- **Inbox triage** — check for urgent emails/messages every few minutes
- **Deploy monitor** — watch a CI pipeline and notify on failure
- **Ambient assistant** — general "anything to do?" loop for an always-on agent
- **Radio station keepalive** — pulse the AI DJ to check if it needs new content

---

## Log format

Pulses are appended to `heartbeat_log.jsonl`:

```json
{
  "ts": 1774916645,
  "heartbeat_id": "abc12345",
  "context": "ERG price: $1.2340 (up 3.21% in 24h)",
  "prompt": "[Heartbeat pulse — 2026-04-01 01:30:00]\n\nContext:\n...\n\nCheck the price...",
  "result": "ERG is up 3.2% — no action needed yet. Will flag if it crosses $1.50."
}
```
