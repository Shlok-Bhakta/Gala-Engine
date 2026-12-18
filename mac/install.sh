#!/bin/zsh
# Install or update the Gala worker on this Mac from this checkout. Safe to rerun.
#
#   mac/install.sh [--root DIR] [--secrets PATH]
#
# --root     Storage root (default: $GALA_REMOTE_ROOT or /Users/Shared/gala-engine).
#            Clients must use the same root.
# --secrets  A directory or .tar.gz/.tgz/.tar.zst made by mac/export-secrets.sh (or an
#            older full data archive). Restores APNs, Web Push, provisioning and build
#            number files. Existing files in the root are never overwritten.
#
# To update the worker later: git pull, then rerun this script.
set -euo pipefail

repo=${0:A:h:h}
root=${GALA_REMOTE_ROOT:-/Users/Shared/gala-engine}
secrets=""
while (( $# )); do
  case $1 in
    --root) root=$2; shift 2 ;;
    --secrets) secrets=$2; shift 2 ;;
    -h|--help) sed -n 2,13p $0; exit 0 ;;
    *) print -u2 "Unknown option: $1"; exit 2 ;;
  esac
done

python=/opt/homebrew/bin/python3
node_bin=/opt/homebrew/opt/node@24/bin
label=com.gala.engine
plist=$HOME/Library/LaunchAgents/$label.plist
assets=(dashboard.html install.html sw.js manifest.webmanifest icon.svg icon-57.png icon-512.png
        webpush.js apns.js package.json package-lock.json)
# Everything that cannot be rebuilt. Keep in sync with mac/export-secrets.sh.
secret_paths=(apns apns-subscriptions.json vapid.json subscriptions.json provisioning build-numbers.json)

[[ $(uname) == Darwin ]] || { print -u2 "Run this on the Mac worker."; exit 1; }
[[ $root == /* && $root != *[[:space:]]* ]] || { print -u2 "--root must be an absolute path without spaces."; exit 1; }
for tool in $python $node_bin/node $node_bin/npm /usr/bin/rsync; do
  [[ -x $tool ]] || { print -u2 "Missing $tool. Install it first: brew install python node@24"; exit 1; }
done

print "Root: $root"
mkdir -p $root
chmod 700 $root

print "Installing worker and web assets from $repo"
install -m 755 $repo/bin/gala $root/service.py
for f in $assets; do install -m 644 $repo/mac/$f $root/$f; done
(cd $root && npm_config_cache=$root/npm-cache PATH=$node_bin:$PATH \
  npm ci --ignore-scripts --no-audit --no-fund --loglevel=error)

if [[ -n $secrets ]]; then
  src=$secrets
  tmp=""
  if [[ -f $secrets ]]; then
    tmp=$(mktemp -d)
    case $secrets in
      *.tar.zst) zstd -dc $secrets | tar -x -C $tmp ;;
      *) tar -xzf $secrets -C $tmp ;;
    esac
    src=$tmp
  fi
  # Accept the secrets at the top level or one folder down (e.g. gala-engine/).
  if [[ ! -e $src/vapid.json && ! -d $src/apns ]]; then
    found=$(find $src -mindepth 2 -maxdepth 2 \( -name vapid.json -o -name apns \) | head -1)
    [[ -n $found ]] || { print -u2 "No Gala secrets found in $secrets"; exit 1; }
    src=${found:h}
  fi
  restored=0
  for p in $secret_paths; do
    [[ -e $src/$p ]] || continue
    if [[ -e $root/$p ]]; then
      print "  keep existing $p"
    else
      cp -Rp $src/$p $root/$p
      restored=$((restored + 1))
      print "  restored $p"
    fi
  done
  chmod -R go-rwx $root/apns $root/provisioning 2>/dev/null || true
  [[ -n $tmp ]] && rm -rf $tmp
  print "Secrets restored: $restored"
fi

print "Writing $plist"
mkdir -p ${plist:h}
cat > $plist <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
	<key>Label</key>
	<string>$label</string>
	<key>ProgramArguments</key>
	<array>
		<string>$python</string>
		<string>$root/service.py</string>
		<string>mac-service</string>
		<string>--root</string>
		<string>$root</string>
	</array>
	<key>EnvironmentVariables</key>
	<dict>
		<key>PYTHONUNBUFFERED</key>
		<string>1</string>
	</dict>
	<key>KeepAlive</key>
	<true/>
	<key>RunAtLoad</key>
	<true/>
	<key>StandardOutPath</key>
	<string>/dev/null</string>
	<key>StandardErrorPath</key>
	<string>/dev/null</string>
</dict>
</plist>
PLIST

uid=$(id -u)
launchctl bootout gui/$uid/$label 2>/dev/null || true
# A worker started by hand (not by launchd), or an rsync daemon left by an old
# worker, would hold the ports.
pkill -f "service.py mac-service" 2>/dev/null || true
pkill -f "rsync --daemon.*--port=18730" 2>/dev/null || true
for i in {1..20}; do
  lsof -nP -iTCP:18730-18732 -sTCP:LISTEN >/dev/null 2>&1 || break
  sleep 0.5
done
launchctl bootstrap gui/$uid $plist

tailscale=$(command -v tailscale || print /Applications/Tailscale.app/Contents/MacOS/Tailscale)
if [[ -x $tailscale ]]; then
  $tailscale serve --bg --https=443 --set-path=/gala http://127.0.0.1:18732 >/dev/null
  print "Tailnet install page: /gala on this Mac's Tailscale HTTPS name"
else
  print -u2 "Tailscale not found; the install page is only on 127.0.0.1:18732."
fi

for i in {1..30}; do
  if health=$(curl -fsS http://127.0.0.1:18731/health 2>/dev/null); then
    print "Worker healthy: $health"
    missing=()
    for p in apns/apns-key.pem vapid.json provisioning; do [[ -e $root/$p ]] || missing+=$p; done
    (( ${#missing} )) && print "Not configured yet (no secrets for): ${missing[*]}. Builds work; signing/push need them."
    exit 0
  fi
  sleep 1
done
print -u2 "Worker did not answer on 127.0.0.1:18731 within 30 s. Check $root/service.log."
exit 1
