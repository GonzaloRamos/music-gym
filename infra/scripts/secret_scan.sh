#!/usr/bin/env bash
# ==============================================================================
# Music Gym — Repository & Frontend Bundle Secret Scanner
# Scans:
#   1. All git-tracked files for committed .env files, API keys, and private keys
#   2. Built frontend bundle (`frontend/dist/`) for leaked keys or server secrets
# Exit code: 0 if clean, 1 if any finding is detected.
# ==============================================================================
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$REPO_ROOT"

FAILURES=0

# Construct sensitive prefix patterns dynamically so this script does not match itself.
P_GEMINI='AI''za[0-9A-Za-z_-]{35}'
P_ANTHROPIC='sk-''ant-[0-9A-Za-z_-]{20,}'
P_OPENAI='sk-''(proj-|live-|test-)?[0-9A-Za-z_-]{20,}'
P_GITHUB='gh''[pousr]_[0-9A-Za-z]{30,}|github_pat_[0-9A-Za-z_]{30,}'
P_AWS='AK''IA[0-9A-Z]{16}'
P_PRIVKEY='-----BEGIN ((RSA|EC|DSA|OPENSSH|PGP) )?PRIVATE KEY-----'

COMBINED_REGEX="(${P_GEMINI}|${P_ANTHROPIC}|${P_OPENAI}|${P_GITHUB}|${P_AWS}|${P_PRIVKEY})"

echo "[secret-scan] Scanning git-tracked files in ${REPO_ROOT}..."

# 1. Verify no real .env files are tracked (only .env.example is permitted)
TRACKED_ENV="$(git ls-files | grep -E '(^|/)\.env(\.[^/]+)?$' | grep -vE '(^|/)\.env\.example$' || true)"
if [[ -n "$TRACKED_ENV" ]]; then
    echo "[FAIL] Forbidden tracked .env file(s) detected:"
    echo "$TRACKED_ENV" | sed 's/^/  - /'
    FAILURES=$((FAILURES + 1))
fi

# 2. Scan all tracked files for API keys & private key material
while IFS= read -r -d '' file; do
    [[ -f "$file" ]] || continue
    # Skip binary files automatically with grep -I
    if MATCHES="$(grep -InE "$COMBINED_REGEX" "$file" 2>/dev/null || true)"; then
        if [[ -n "$MATCHES" ]]; then
            echo "[FAIL] Potential secret pattern found in tracked file: ${file}"
            echo "$MATCHES" | awk -F: '{print "  line " $1 ": [REDACTED]"}'
            FAILURES=$((FAILURES + 1))
        fi
    fi
done < <(git ls-files -z)

# 3. Scan built frontend bundle if present (must never contain keys or server secret identifiers)
FRONTEND_DIST="${REPO_ROOT}/frontend/dist"
if [[ -d "$FRONTEND_DIST" ]]; then
    echo "[secret-scan] Scanning built frontend bundle (${FRONTEND_DIST})..."
    BUNDLE_REGEX="(${COMBINED_REGEX}|GEMINI_API_KEY|DATABASE_ADMIN_URL|JWT_SECRET)"
    while IFS= read -r -d '' file; do
        if MATCHES="$(grep -InE "$BUNDLE_REGEX" "$file" 2>/dev/null || true)"; then
            if [[ -n "$MATCHES" ]]; then
                REL_PATH="${file#"${REPO_ROOT}/"}"
                echo "[FAIL] Sensitive token or backend secret name leaked in frontend bundle: ${REL_PATH}"
                echo "$MATCHES" | awk -F: '{print "  line " $1 ": [REDACTED]"}'
                FAILURES=$((FAILURES + 1))
            fi
        fi
    done < <(find "$FRONTEND_DIST" -type f -print0)
else
    echo "[secret-scan] frontend/dist not present yet (skipping bundle scan)."
fi

if [[ "$FAILURES" -gt 0 ]]; then
    echo "[secret-scan] FAILED with ${FAILURES} issue(s)."
    exit 1
fi

echo "[secret-scan] PASS — no leaked secrets or forbidden .env files detected."
exit 0
