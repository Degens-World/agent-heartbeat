#!/usr/bin/env bash
# context_ergo_price.sh
# Fetches the current ERG price and 24h change for use as heartbeat context.
# Usage in heartbeat_register: context_cmd="bash /path/to/context_ergo_price.sh"

curl -s "https://api.coingecko.com/api/v3/simple/price?ids=ergo&vs_currencies=usd&include_24hr_change=true" \
  | python3 -c "
import json, sys
d = json.load(sys.stdin).get('ergo', {})
usd = d.get('usd', 'N/A')
change = d.get('usd_24h_change', 0)
direction = 'up' if change >= 0 else 'down'
print(f'ERG price: \${usd:.4f} ({direction} {abs(change):.2f}% in 24h)')
"
