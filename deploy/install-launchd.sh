#!/bin/zsh
# Install a self-contained runtime outside Documents for launchd (launchd stalled running from ~/Documents).
# Copies collector/ and .env to ~/Library/Application Support/AmazfitAI and (re)starts the LaunchAgent.
set -euo pipefail
REPO="${0:A:h:h}"
PY="$(command -v python3)"
RUNTIME="$HOME/Library/Application Support/AmazfitAI"
DEST="$HOME/Library/LaunchAgents/com.amazfitai.collector.plist"
"$PY" - "$REPO" "$RUNTIME" "$DEST" <<'PY'
import pathlib
import plistlib
import shutil
import sys

repo, runtime, dest = map(pathlib.Path, sys.argv[1:])
runtime.mkdir(parents=True, exist_ok=True, mode=0o700)
(runtime / 'out').mkdir(exist_ok=True, mode=0o700)
shutil.copytree(repo / 'collector', runtime / 'collector', dirs_exist_ok=True,
                ignore=shutil.ignore_patterns('__pycache__', 'tests', '*.pyc'))
# Settings (host, port, key, Grok cookie) travel with the runtime, readable only by you.
if (repo / '.env').exists():
    shutil.copy2(repo / '.env', runtime / '.env')
    (runtime / '.env').chmod(0o600)
else:
    print('warning: no .env found; using defaults (cp .env.example .env)')
# Preserve the last good snapshot when upgrading or reinstalling.
if not (runtime / 'out/usage.json').exists() and (repo / 'out/usage.json').exists():
    shutil.copy2(repo / 'out/usage.json', runtime / 'out/usage.json')
with (repo / 'deploy/com.amazfitai.collector.plist').open('rb') as f:
    config = plistlib.load(f)
config['ProgramArguments'][0] = sys.executable
config['WorkingDirectory'] = str(runtime)
config['StandardOutPath'] = config['StandardErrorPath'] = str(runtime / 'out/collector.log')
config['Umask'] = 0o077
dest.parent.mkdir(parents=True, exist_ok=True)
with dest.open('wb') as f:
    plistlib.dump(config, f)
print(f'Runtime installed: {runtime}')
PY
launchctl bootout "gui/$(id -u)/com.amazfitai.collector" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$DEST"
echo "collector installed: curl -s localhost:8787/healthz"
echo "Re-run this installer after updating collector code."
