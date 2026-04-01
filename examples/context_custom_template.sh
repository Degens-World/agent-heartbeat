#!/usr/bin/env bash
# context_custom_template.sh
# Template for building your own context fetcher.
# Replace each section with whatever data your agent needs.
#
# Usage: context_cmd="bash /path/to/context_custom_template.sh"

echo "=== Agent Context — $(date) ==="

# Example: check a local file for new lines since last run
# WATCHED_FILE="/path/to/watched.log"
# LAST_LINE_FILE="/tmp/heartbeat_lastline"
# last=$(cat "$LAST_LINE_FILE" 2>/dev/null || echo "0")
# new_lines=$(tail -n +"$last" "$WATCHED_FILE" | wc -l)
# echo "New log lines since last check: $new_lines"
# wc -l < "$WATCHED_FILE" > "$LAST_LINE_FILE"

# Example: ping an API and surface status
# STATUS=$(curl -s -o /dev/null -w "%{http_code}" https://your-api.com/health)
# echo "API health: HTTP $STATUS"

# Example: count unread emails (requires a local mail tool)
# UNREAD=$(cat ~/Mail/INBOX | grep "^Status: O" | wc -l)
# echo "Unread emails: $UNREAD"

echo "(replace this template with your own context sources)"
