#!/usr/bin/env python3
"""
server.py — Agent Heartbeat MCP Server
=======================================
A heartbeat loop for AI agents. Registers recurring pulses that fire a prompt
at a configurable interval, optionally injecting live context (prices, files,
API data) before asking the agent: "Is there anything worth doing right now?"

Each pulse spawns a Claude Code sub-agent via `claude -p "..."` so it can
take real action — not just answer.

Add to your MCP client config:
  {
    "mcpServers": {
      "heartbeat": {
        "command": "python",
        "args": ["D:/Agent Heartbeat/server.py"]
      }
    }
  }

Typical flow:
  1. heartbeat_register(name, interval_secs, prompt)
  2. heartbeat_list()                — see what's running
  3. heartbeat_peek(id)              — check last pulse result
  4. heartbeat_stop(id)              — cancel when done
"""

import json
import os
import pathlib
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

from mcp.server.fastmcp import FastMCP

# ---------------------------------------------------------------------------
# Server init
# ---------------------------------------------------------------------------

mcp = FastMCP(
    "heartbeat",
    instructions=(
        "Agent Heartbeat — keeps an AI agent alive and self-directed.\n\n"
        "Typical flow:\n"
        "1. heartbeat_register(name, interval_secs, prompt) — start a heartbeat\n"
        "2. heartbeat_list() — see all active heartbeats\n"
        "3. heartbeat_peek(heartbeat_id) — read the last pulse result\n"
        "4. heartbeat_stop(heartbeat_id) — stop when done\n\n"
        "Each pulse optionally runs a context_cmd (shell command) whose stdout is "
        "injected into the prompt before asking the agent what to do. "
        "Results are logged to heartbeat_log.jsonl in the server directory."
    ),
)

# ---------------------------------------------------------------------------
# State
# ---------------------------------------------------------------------------

SERVER_DIR   = pathlib.Path(__file__).parent.resolve()
LOG_FILE     = SERVER_DIR / "heartbeat_log.jsonl"
STATE_FILE   = SERVER_DIR / "heartbeat_state.json"

_heartbeats: dict[str, dict] = {}   # id -> config + state
_threads:    dict[str, threading.Thread] = {}
_stop_flags: dict[str, threading.Event] = {}
_lock = threading.Lock()


def _load_state():
    if STATE_FILE.exists():
        try:
            data = json.loads(STATE_FILE.read_text(encoding="utf-8"))
            # Only restore metadata, not running threads
            for hid, hb in data.items():
                hb["status"] = "stopped"
                _heartbeats[hid] = hb
        except Exception:
            pass


def _save_state():
    STATE_FILE.write_text(
        json.dumps(_heartbeats, indent=2, default=str),
        encoding="utf-8",
    )


def _log(heartbeat_id: str, context: str, prompt_sent: str, result: str):
    entry = {
        "ts":           int(time.time()),
        "heartbeat_id": heartbeat_id,
        "context":      context[:500] if context else "",
        "prompt":       prompt_sent[:300],
        "result":       result[:1000],
    }
    with open(LOG_FILE, "a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")


# ---------------------------------------------------------------------------
# Heartbeat runner
# ---------------------------------------------------------------------------

def _gather_context(context_cmd: str) -> str:
    """Run context_cmd and return its stdout, or empty string on failure."""
    if not context_cmd:
        return ""
    try:
        result = subprocess.run(
            context_cmd,
            shell=True,
            capture_output=True,
            text=True,
            timeout=30,
            stdin=subprocess.DEVNULL,
        )
        return result.stdout.strip()
    except Exception as e:
        return f"[context error: {e}]"


def _call_ollama(model: str, prompt: str, ollama_url: str, timeout: int) -> str:
    """Call local Ollama API and return the response text."""
    payload = json.dumps({"model": model, "prompt": prompt, "stream": False}).encode()
    req = urllib.request.Request(
        f"{ollama_url.rstrip('/')}/api/generate",
        data=payload,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode())
            return data.get("response", "").strip()
    except Exception as e:
        return f"[ollama error: {e}]"


def _call_claude(claude_bin: str, prompt: str, timeout: int) -> str:
    """Spawn Claude Code in non-interactive mode and return output."""
    try:
        proc = subprocess.run(
            [claude_bin, "--dangerously-skip-permissions", "-p", prompt],
            capture_output=True,
            text=True,
            timeout=timeout,
            stdin=subprocess.DEVNULL,
        )
        return (proc.stdout or "").strip() or proc.stderr.strip() or "(no output)"
    except FileNotFoundError:
        return "[claude not found — ensure `claude` is on PATH or set claude_bin]"
    except subprocess.TimeoutExpired:
        return "[claude timed out]"
    except Exception as e:
        return f"[error: {e}]"


def _fire_pulse(heartbeat_id: str):
    """Run one heartbeat pulse — gather context, build prompt, call Ollama and/or Claude."""
    with _lock:
        if heartbeat_id not in _heartbeats:
            return
        hb = _heartbeats[heartbeat_id]

    context     = _gather_context(hb.get("context_cmd", ""))
    base_prompt = hb.get("prompt", "Is there anything worth doing right now?")
    now_str     = time.strftime("%Y-%m-%d %H:%M:%S")

    parts = [f"[Heartbeat pulse — {now_str}]"]
    if context:
        parts.append(f"Context:\n{context}")
    parts.append(base_prompt)
    full_prompt = "\n\n".join(parts)

    ollama_model = hb.get("ollama_model", "")
    claude_bin   = hb.get("claude_bin", "claude")

    if ollama_model:
        # ── Ollama-first mode ────────────────────────────────────────────────
        # Ask Ollama whether action is needed. It should reply:
        #   "IDLE" if nothing to do, or
        #   "ACTION: <specific task for Claude>" if something should be done.
        ollama_url     = hb.get("ollama_url", "http://localhost:11434")
        ollama_timeout = int(hb.get("ollama_timeout_secs", 60))
        decision_prompt = (
            full_prompt + "\n\n"
            "Based on the above context and task, decide:\n"
            "- If there is nothing useful to do right now, reply with exactly: IDLE\n"
            "- If action is needed, reply with: ACTION: <concise description of what to do>\n"
            "Reply with IDLE or ACTION only. No other text."
        )
        ollama_reply = _call_ollama(ollama_model, decision_prompt, ollama_url, ollama_timeout)

        if ollama_reply.upper().startswith("ACTION:"):
            # Ollama flagged work to do — pass the specific task to Claude
            task = ollama_reply[len("ACTION:"):].strip()
            claude_prompt = (
                f"[Heartbeat pulse — {now_str}]\n\n"
                f"Ollama ({ollama_model}) determined the following action is needed:\n{task}\n\n"
                f"Original context:\n{context}\n\n"
                f"Please carry out the task now."
            )
            claude_result = _call_claude(claude_bin, claude_prompt, int(hb.get("claude_timeout_secs", 120)))
            result = f"[ollama→claude] {ollama_reply}\n\nClaude: {claude_result}"
        else:
            # Ollama said IDLE (or errored) — no Claude call, zero tokens burned
            result = f"[ollama:{ollama_model}] {ollama_reply or 'IDLE'}"
    else:
        # ── Claude-only mode (original behaviour) ────────────────────────────
        result = _call_claude(claude_bin, full_prompt, int(hb.get("claude_timeout_secs", 120)))

    _log(heartbeat_id, context, full_prompt, result)

    with _lock:
        if heartbeat_id in _heartbeats:
            _heartbeats[heartbeat_id]["last_fired_at"] = int(time.time())
            _heartbeats[heartbeat_id]["last_result"]   = result[:500]
            _heartbeats[heartbeat_id]["pulse_count"]   = hb.get("pulse_count", 0) + 1
            _save_state()

    print(f"[heartbeat:{heartbeat_id}] pulse #{hb.get('pulse_count', 0) + 1} fired — {result[:80]}...")


def _heartbeat_loop(heartbeat_id: str, stop_event: threading.Event):
    """Background thread: sleep interval, fire pulse, repeat."""
    with _lock:
        hb = _heartbeats.get(heartbeat_id, {})
    interval = int(hb.get("interval_secs", 60))

    # Optional: fire immediately on first start (non-blocking so the interval loop starts right away)
    if hb.get("fire_on_start", False):
        threading.Thread(target=_fire_pulse, args=(heartbeat_id,), daemon=True).start()

    while not stop_event.wait(timeout=interval):
        with _lock:
            if heartbeat_id not in _heartbeats:
                break
            status = _heartbeats[heartbeat_id].get("status")
        if status != "running":
            break
        _fire_pulse(heartbeat_id)

    with _lock:
        if heartbeat_id in _heartbeats:
            _heartbeats[heartbeat_id]["status"] = "stopped"
            _save_state()
    print(f"[heartbeat:{heartbeat_id}] stopped")


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------

@mcp.tool()
def heartbeat_register(
    name: str,
    interval_secs: int = 60,
    prompt: str = "Is there anything worth doing right now?",
    context_cmd: str = "",
    fire_on_start: bool = False,
    claude_bin: str = "claude",
    claude_timeout_secs: int = 120,
    ollama_model: str = "",
    ollama_url: str = "http://localhost:11434",
    ollama_timeout_secs: int = 60,
) -> dict:
    """
    Register a new heartbeat. Returns a heartbeat_id.

    Parameters
    ----------
    name                 : Human-readable label (e.g. "ergo-price-watch")
    interval_secs        : How often to fire (default: 60)
    prompt               : What to ask the agent each pulse.
    context_cmd          : Shell command whose stdout is injected before the prompt.
    fire_on_start        : If true, fire one pulse immediately on registration.
    claude_bin           : Path/name of the claude CLI binary (default: "claude")
    claude_timeout_secs  : Max seconds to wait for Claude (default: 120)
    ollama_model         : If set, Ollama runs first to decide if action is needed.
                           Claude only fires when Ollama says action is required.
                           E.g. "gemma3:12b", "llama3", "mistral"
                           Leave blank to use Claude for every pulse (original behaviour).
    ollama_url           : Ollama API base URL (default: "http://localhost:11434")
    ollama_timeout_secs  : Max seconds to wait for Ollama (default: 60)
    """
    heartbeat_id = str(uuid.uuid4())[:8]

    with _lock:
        _heartbeats[heartbeat_id] = {
            "id":                    heartbeat_id,
            "name":                  name,
            "interval_secs":         interval_secs,
            "prompt":                prompt,
            "context_cmd":           context_cmd,
            "fire_on_start":         fire_on_start,
            "claude_bin":            claude_bin,
            "claude_timeout_secs":   claude_timeout_secs,
            "ollama_model":          ollama_model,
            "ollama_url":            ollama_url,
            "ollama_timeout_secs":   ollama_timeout_secs,
            "status":                "running",
            "registered_at":         int(time.time()),
            "last_fired_at":         None,
            "last_result":           None,
            "pulse_count":           0,
        }
        _save_state()

    stop_event = threading.Event()
    _stop_flags[heartbeat_id] = stop_event
    t = threading.Thread(
        target=_heartbeat_loop,
        args=(heartbeat_id, stop_event),
        daemon=True,
        name=f"heartbeat-{heartbeat_id}",
    )
    _threads[heartbeat_id] = t
    t.start()

    print(f"[heartbeat:{heartbeat_id}] registered '{name}' — every {interval_secs}s")

    return {
        "heartbeat_id":  heartbeat_id,
        "name":          name,
        "interval_secs": interval_secs,
        "status":        "running",
        "next_pulse_in": f"{interval_secs}s" if not fire_on_start else "firing now",
        "tip":           f"Call heartbeat_peek('{heartbeat_id}') to read last pulse result.",
    }


@mcp.tool()
def heartbeat_list() -> list[dict]:
    """List all registered heartbeats and their current status."""
    with _lock:
        return [
            {
                "heartbeat_id":  hid,
                "name":          hb.get("name"),
                "status":        hb.get("status"),
                "interval_secs": hb.get("interval_secs"),
                "pulse_count":   hb.get("pulse_count", 0),
                "last_fired_at": hb.get("last_fired_at"),
                "next_fire_in":  (
                    max(0, hb["interval_secs"] - (int(time.time()) - hb["last_fired_at"]))
                    if hb.get("last_fired_at") else hb.get("interval_secs")
                ),
            }
            for hid, hb in _heartbeats.items()
        ]


@mcp.tool()
def heartbeat_peek(heartbeat_id: str) -> dict:
    """
    Read the last pulse result for a heartbeat without waiting for the next one.
    """
    with _lock:
        hb = _heartbeats.get(heartbeat_id)
    if not hb:
        return {"error": f"Unknown heartbeat_id: {heartbeat_id}"}

    last_fired = hb.get("last_fired_at")
    return {
        "heartbeat_id": heartbeat_id,
        "name":         hb.get("name"),
        "status":       hb.get("status"),
        "pulse_count":  hb.get("pulse_count", 0),
        "last_fired_at": last_fired,
        "seconds_ago":  int(time.time()) - last_fired if last_fired else None,
        "last_result":  hb.get("last_result") or "(no pulses fired yet)",
    }


@mcp.tool()
def heartbeat_fire_now(heartbeat_id: str) -> dict:
    """
    Manually trigger one pulse immediately, outside the normal schedule.
    """
    with _lock:
        if heartbeat_id not in _heartbeats:
            return {"error": f"Unknown heartbeat_id: {heartbeat_id}"}

    threading.Thread(
        target=_fire_pulse,
        args=(heartbeat_id,),
        daemon=True,
    ).start()

    return {"status": "firing", "heartbeat_id": heartbeat_id}


@mcp.tool()
def heartbeat_update(
    heartbeat_id: str,
    interval_secs: int = 0,
    prompt: str = "",
    context_cmd: str = "",
) -> dict:
    """
    Update an existing heartbeat's interval, prompt, or context command.
    Only fields you pass will be changed. The heartbeat keeps running.
    """
    with _lock:
        if heartbeat_id not in _heartbeats:
            return {"error": f"Unknown heartbeat_id: {heartbeat_id}"}
        hb = _heartbeats[heartbeat_id]
        if interval_secs > 0:
            hb["interval_secs"] = interval_secs
        if prompt:
            hb["prompt"] = prompt
        if context_cmd != "":
            hb["context_cmd"] = context_cmd
        _save_state()
        return {"status": "updated", "heartbeat_id": heartbeat_id, "config": hb}


@mcp.tool()
def heartbeat_stop(heartbeat_id: str) -> dict:
    """Stop a running heartbeat. The agent will no longer receive pulses."""
    with _lock:
        if heartbeat_id not in _heartbeats:
            return {"error": f"Unknown heartbeat_id: {heartbeat_id}"}
        _heartbeats[heartbeat_id]["status"] = "stopped"
        _save_state()

    stop_event = _stop_flags.get(heartbeat_id)
    if stop_event:
        stop_event.set()

    return {"status": "stopped", "heartbeat_id": heartbeat_id}


@mcp.tool()
def heartbeat_log(heartbeat_id: str = "", last_n: int = 20) -> list[dict]:
    """
    Read the pulse log. Optionally filter by heartbeat_id and limit entries.

    Parameters
    ----------
    heartbeat_id : Filter to a specific heartbeat (leave blank for all)
    last_n       : How many recent entries to return (default: 20)
    """
    if not LOG_FILE.exists():
        return []
    entries = []
    try:
        lines = LOG_FILE.read_text(encoding="utf-8").strip().splitlines()
        for line in reversed(lines):
            try:
                entry = json.loads(line)
                if heartbeat_id and entry.get("heartbeat_id") != heartbeat_id:
                    continue
                entries.append(entry)
                if len(entries) >= last_n:
                    break
            except Exception:
                continue
    except Exception:
        pass
    return entries


@mcp.tool()
def heartbeat_delete(heartbeat_id: str) -> dict:
    """Stop and permanently remove a heartbeat from the registry."""
    heartbeat_stop(heartbeat_id)
    with _lock:
        _heartbeats.pop(heartbeat_id, None)
        _stop_flags.pop(heartbeat_id, None)
        _threads.pop(heartbeat_id, None)
        _save_state()
    return {"status": "deleted", "heartbeat_id": heartbeat_id}


# ---------------------------------------------------------------------------
# Startup
# ---------------------------------------------------------------------------

_load_state()

if __name__ == "__main__":
    mcp.run()
