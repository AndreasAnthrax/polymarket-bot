#!/bin/bash
# Install the Polymarket 8am daily cron job
(crontab -l 2>/dev/null | grep -v '/Users/andydominguez/code/polymarket-bot/scan.sh' ; echo '0 8 * * * /Users/andydominguez/code/polymarket-bot/scan.sh') | crontab -
echo "Cron installed. Current crontab:"
crontab -l
