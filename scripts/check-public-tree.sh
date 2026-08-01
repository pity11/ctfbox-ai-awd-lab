#!/usr/bin/env bash
set -euo pipefail

cd "$(git rev-parse --show-toplevel)"

bad=0
publishable_files=()
while IFS= read -r -d '' file; do
    if [[ -f "$file" ]]; then
        publishable_files+=("$file")
    fi
done < <(git ls-files -z --cached --others --exclude-standard)

for path in \
    config.json \
    ai-bots/provider.env \
    ai-bots/state \
    ai-bots/logs; do
    if git ls-files --cached --others --exclude-standard "$path" "$path/**" | grep -q .; then
        echo "ERROR: sensitive runtime path is tracked: $path" >&2
        bad=1
    fi
done

if git ls-files --cached --others --exclude-standard \
    'wireguard-team*.conf' '*.pem' '*.key' '*.p12' '*.pfx' | grep -q .; then
    echo "ERROR: a private-key-like file is tracked" >&2
    git ls-files --cached --others --exclude-standard \
        'wireguard-team*.conf' '*.pem' '*.key' '*.p12' '*.pfx' >&2
    bad=1
fi

secret_hits=""
api_key_hits=""
if [[ "${#publishable_files[@]}" -gt 0 ]]; then
    secret_hits="$(grep -IHnE \
        'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{20,}' \
        "${publishable_files[@]}" || true)"
    api_key_hits="$(grep -IHnE 'OPENAI_API_KEY=.{12,}' "${publishable_files[@]}" \
        | grep -Eiv 'replace|your-|example|change-me|\$\{|<.*>' || true)"
fi

if [[ -n "$secret_hits" ]]; then
    echo "$secret_hits" >&2
    echo "ERROR: possible private key or access token in tracked files" >&2
    bad=1
fi

if [[ -n "$api_key_hits" ]]; then
    echo "$api_key_hits" >&2
    echo "ERROR: possible provider key assignment in tracked files" >&2
    bad=1
fi

if [[ "$bad" -ne 0 ]]; then
    echo "Public-tree check failed. Rotate any exposed credential before publishing." >&2
    exit 1
fi

echo "Public-tree check passed for tracked and publishable untracked files."
echo "Also scan full Git history with GitHub Secret Scanning or Gitleaks before publishing."
