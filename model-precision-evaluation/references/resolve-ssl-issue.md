# SSL Certificate Issue Resolution

Use this file only when outbound HTTPS fails with certificate verification under a configured enterprise proxy. Do not use it for DNS, timeout, proxy authentication, firewall, or HTTP status failures.

## Security Contract

- Keep trust changes task-scoped. Do not modify the system trust store, shell startup files, Python `sitecustomize.py`, or global `pip`/Git configuration.
- Never use `GIT_SSL_NO_VERIFY`, `git http.sslVerify=false`, `curl -k`, `--insecure`, or a similar verification bypass.
- Prefer a CA file supplied by the user or enterprise administrator.
- Treat a CA discovered through the proxy as untrusted until its SHA256 fingerprint is confirmed. Discovery must not create an active bundle by itself.
- Never print, persist, or place proxy passwords in command arguments. `scripts/prepare_proxy_ca_bundle.py` passes Basic proxy credentials to OpenSSL through a child-only environment variable.
- If the proxy uses NTLM, Kerberos, HTTPS-to-proxy, or another mode unsupported by OpenSSL HTTP CONNECT, stop discovery and request an approved CA file.

## Diagnose First

Confirm that a proxy exists without printing its URL or credentials:

```bash
python3 - <<'PY'
import os
names = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
configured = [name for name in names if os.environ.get(name)]
print("configured_proxy_variables=" + ",".join(configured))
raise SystemExit(0 if configured else 2)
PY
```

Reproduce the failure with the exact target and preserve the error. Continue only for `CERTIFICATE_VERIFY_FAILED`, `self-signed certificate in certificate chain`, `unable to get local issuer certificate`, or an equivalent trust-chain error. A `407 Proxy Authentication Required` is an authentication problem, not proof that a CA repair is needed.

## Select A Task Directory

Use a durable task directory when `model_id` is known. Otherwise use a new temporary directory and record it in `precision_test.log`:

```bash
export MODEL_PRECISION_ROOT="${MODEL_PRECISION_ROOT:-$PWD}"
export SSL_OUTPUT_DIR="${SSL_OUTPUT_DIR:-$MODEL_PRECISION_ROOT/result/<model_id>/ssl}"
mkdir -p "$SSL_OUTPUT_DIR"
```

Replace `<model_id>` before running the command. Never reuse SSL artifacts from another task without revalidating the CA fingerprint and validity.

## Preferred Path: Approved CA File

When the user or enterprise administrator provides a PEM CA file, extend the current public bundle without changing global trust:

```bash
python3 model-precision-evaluation/scripts/prepare_proxy_ca_bundle.py \
  --output-dir "$SSL_OUTPUT_DIR" \
  --target-url https://github.com \
  --ca-file /path/to/approved-enterprise-ca.pem
```

Add `--base-ca /path/to/public-ca-bundle.pem` when the current public CA bundle cannot be detected. Add `--expected-sha256 <fingerprint>` when the CA fingerprint was supplied independently.

## Discovery Path: Fingerprint Approval Required

Use discovery only when an approved CA file is unavailable. The script parses authenticated HTTP proxy URLs, uses OpenSSL HTTP CONNECT with SNI, and filters the returned chain for one valid self-signed `CA:TRUE` root.

```bash
python3 model-precision-evaluation/scripts/prepare_proxy_ca_bundle.py \
  --output-dir "$SSL_OUTPUT_DIR" \
  --target-url https://github.com
```

The first run must return `status=approval_required` and write only a candidate CA plus `ssl-source.json`. Record its subject, issuer, validity, and SHA256 fingerprint. Confirm the fingerprint from an enterprise-approved source or an explicit user reply; do not infer approval from successful proxy discovery.

After confirmation, rerun discovery with the exact fingerprint:

```bash
export APPROVED_CA_SHA256=replace-with-approved-sha256-fingerprint
python3 model-precision-evaluation/scripts/prepare_proxy_ca_bundle.py \
  --output-dir "$SSL_OUTPUT_DIR" \
  --target-url https://github.com \
  --expected-sha256 "$APPROVED_CA_SHA256"
```

If the chain has no self-signed root, has multiple root candidates, contains an expired CA, returns `407`, or the fingerprint differs, stop and request an approved CA file. Do not select a leaf or intermediate certificate as the root.

## Activate The Task Bundle

Only `status=ready` permits activation:

```bash
grep -q '"status": "ready"' "$SSL_OUTPUT_DIR/ssl-source.json"
source "$SSL_OUTPUT_DIR/ssl-env.sh"
```

The environment file sets only task-level values:

```text
SSL_CERT_FILE
REQUESTS_CA_BUNDLE
CURL_CA_BUNDLE
GIT_SSL_CAINFO
PIP_CERT
```

It does not store proxy credentials or modify system/global configuration. Source it again in every new shell used by the same task.

## Verify Without Bypasses

Validate every client needed by the workflow. Use the actual source URLs when they differ from these examples:

```bash
curl -fsS -o /dev/null -w 'curl_status=%{http_code}\n' https://github.com
git ls-remote https://github.com/open-compass/VLMEvalKit.git refs/heads/main >/dev/null
python3 -c "import urllib.request; print(urllib.request.urlopen('https://github.com', timeout=30).status)"
python3 -c "import requests; print(requests.get('https://github.com', timeout=30).status_code)"
python3 -m pip index versions pip --index-url https://pypi.org/simple --disable-pip-version-check >/dev/null
```

Require successful verification for Git, curl, Python, and `pip` paths that the task will use. Preserve `ssl-source.json`, the verification results, and any failure evidence in the task log.

## Validated Reference

Validated on 2026-07-30 with OpenSSL `3.0.2`, an authenticated enterprise HTTP CONNECT proxy, GitHub, and PyPI. Removing the enterprise root from an isolated bundle caused expected certificate failures in curl, Git, `urllib`, and `requests`; restoring the approved root produced curl/urllib/requests HTTP `200`, successful `git ls-remote`, and a successful `pip index` query. No verification bypass or system trust-store change was used.
