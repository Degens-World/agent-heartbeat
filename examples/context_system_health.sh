#!/usr/bin/env bash
# context_system_health.sh
# Injects CPU, memory, and disk usage as heartbeat context.
# Usage: context_cmd="bash /path/to/context_system_health.sh"

echo "=== System Health ==="
echo "Time: $(date)"

# CPU (Linux/Mac/Git Bash)
if command -v top &>/dev/null; then
  CPU=$(top -bn1 2>/dev/null | grep "Cpu(s)" | awk '{print $2}' | cut -d'%' -f1)
  [ -z "$CPU" ] && CPU="N/A"
  echo "CPU usage: ${CPU}%"
fi

# Memory
if command -v free &>/dev/null; then
  MEM=$(free -m | awk 'NR==2{printf "%.1f%% used (%s MB / %s MB)", $3*100/$2, $3, $2}')
  echo "Memory: $MEM"
fi

# Disk
if command -v df &>/dev/null; then
  DISK=$(df -h / 2>/dev/null | awk 'NR==2{print $5 " used on / (" $4 " free)"}')
  echo "Disk: $DISK"
fi
