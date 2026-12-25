#!/usr/bin/env bash
set -euo pipefail

# Fails when gitleaks finds a secret in the commits after $BASE_SHA up to
# $HEAD_SHA, for the gitleaks job in .github/workflows/security.yml.
# dev/check-repo.sh reads only the final tree, so a secret added in one commit
# and removed in the next passes it. This reads every commit, and the full
# history when $BASE_SHA is empty or not in the repository, as after a force
# push. Needs gitleaks on PATH; install-gitleaks.sh puts it there.
#
#   BASE_SHA=<sha> HEAD_SHA=<sha> .github/scripts/scan-secrets.sh

: "${HEAD_SHA:?}"
if [[ -n "${BASE_SHA:-}" ]] && git cat-file -e "$BASE_SHA^{commit}" 2>/dev/null; then
  gitleaks git --redact --no-banner --verbose --log-opts="$BASE_SHA..$HEAD_SHA"
else
  gitleaks git --redact --no-banner --verbose
fi
