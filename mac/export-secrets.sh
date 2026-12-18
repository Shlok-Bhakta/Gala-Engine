#!/bin/zsh
# Save the Gala worker's secrets (everything that cannot be rebuilt) to one archive.
#
#   mac/export-secrets.sh [OUTPUT.tar.gz]
#
# Keep the archive off the Mac, somewhere private. Restore with
# `mac/install.sh --secrets OUTPUT.tar.gz`. Mirrors, caches and IPAs are not included;
# Gala rebuilds them.
set -euo pipefail

root=${GALA_REMOTE_ROOT:-/Users/Shared/gala-engine}
out=${1:-$PWD/gala-secrets-$(date +%Y%m%d).tar.gz}
# Keep in sync with secret_paths in mac/install.sh.
secret_paths=(apns apns-subscriptions.json vapid.json subscriptions.json provisioning signing build-numbers.json)

present=()
for p in $secret_paths; do [[ -e $root/$p ]] && present+=$p; done
(( ${#present} )) || { print -u2 "No secrets found under $root"; exit 1; }
umask 077
tar -czf $out -C $root $present
print "Wrote $out (${present[*]})"
