#!/usr/bin/env python3
"""Prepare a task-scoped CA bundle for an authenticated HTTP proxy."""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import shutil
import ssl
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping, Sequence
from urllib.parse import unquote, urlsplit


PROXY_ENV_NAMES = ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy")
PEM_PATTERN = re.compile(r"-----BEGIN CERTIFICATE-----.*?-----END CERTIFICATE-----", re.DOTALL)


@dataclass(frozen=True)
class ProxyConfig:
    host: str
    port: int
    username: str | None = None
    password: str | None = field(default=None, repr=False)
    source_env: str | None = None

    @property
    def endpoint(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


@dataclass(frozen=True)
class TargetConfig:
    url: str
    host: str
    port: int

    @property
    def endpoint(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


@dataclass(frozen=True)
class CertificateInfo:
    pem: str = field(repr=False)
    subject: str
    issuer: str
    not_before: str
    not_after: str
    sha256: str
    is_ca: bool
    is_self_signed: bool
    is_currently_valid: bool


def parse_proxy_url(raw_value: str, source_env: str | None = None) -> ProxyConfig:
    value = raw_value.strip()
    if not value:
        raise ValueError("proxy URL is empty")
    parsed = urlsplit(value if "://" in value else f"http://{value}")
    if parsed.scheme.lower() != "http":
        raise ValueError("certificate discovery supports HTTP CONNECT proxies only")
    try:
        host = parsed.hostname
        port = parsed.port
    except ValueError as exc:
        raise ValueError("proxy URL contains an invalid port") from exc
    if not host or port is None:
        raise ValueError("proxy URL must include host and port")
    if parsed.path not in {"", "/"} or parsed.query or parsed.fragment:
        raise ValueError("proxy URL must not include a path, query, or fragment")
    username = unquote(parsed.username) if parsed.username is not None else None
    password = unquote(parsed.password) if parsed.password is not None else None
    return ProxyConfig(host=host, port=port, username=username, password=password, source_env=source_env)


def resolve_proxy_config(environment: Mapping[str, str]) -> ProxyConfig:
    for name in PROXY_ENV_NAMES:
        value = environment.get(name)
        if value:
            return parse_proxy_url(value, source_env=name)
    raise ValueError("no HTTP or HTTPS proxy environment variable is configured")


def parse_target_url(raw_value: str) -> TargetConfig:
    parsed = urlsplit(raw_value)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError("target URL must be an absolute HTTPS URL")
    if parsed.username is not None or parsed.password is not None:
        raise ValueError("target URL must not contain credentials")
    try:
        port = parsed.port or 443
    except ValueError as exc:
        raise ValueError("target URL contains an invalid port") from exc
    return TargetConfig(url=raw_value, host=parsed.hostname, port=port)


def normalize_sha256(value: str) -> str:
    normalized = re.sub(r"[:\s]", "", value)
    if re.fullmatch(r"[0-9a-fA-F]{64}", normalized) is None:
        raise ValueError("SHA256 fingerprint must contain exactly 64 hexadecimal characters")
    return normalized.lower()


def build_openssl_command(
    proxy: ProxyConfig,
    target: TargetConfig,
) -> tuple[list[str], dict[str, str]]:
    command = [
        "openssl",
        "s_client",
        "-proxy",
        proxy.endpoint,
        "-connect",
        target.endpoint,
        "-servername",
        target.host,
        "-showcerts",
    ]
    child_environment = os.environ.copy()
    if proxy.username is not None:
        child_environment["MODEL_PRECISION_PROXY_PASSWORD"] = proxy.password or ""
        command.extend(
            [
                "-proxy_user",
                proxy.username,
                "-proxy_pass",
                "env:MODEL_PRECISION_PROXY_PASSWORD",
            ]
        )
    return command, child_environment


def extract_pem_certificates(value: str) -> list[str]:
    return [match.strip() + "\n" for match in PEM_PATTERN.findall(value)]


def discover_proxy_chain(proxy: ProxyConfig, target: TargetConfig, output_dir: Path) -> list[str]:
    if shutil.which("openssl") is None:
        raise RuntimeError("openssl is required for proxy certificate discovery")
    command, child_environment = build_openssl_command(proxy, target)
    completed = subprocess.run(
        command,
        input="",
        capture_output=True,
        text=True,
        env=child_environment,
        timeout=30,
        check=False,
    )
    _write_private_text(output_dir / "openssl-stderr.log", completed.stderr)
    if "HTTP CONNECT failed" in completed.stderr:
        if "407" in completed.stderr:
            raise RuntimeError("proxy authentication was required, rejected, or unsupported by openssl")
        raise RuntimeError("the proxy rejected the HTTP CONNECT request")
    certificates = extract_pem_certificates(completed.stdout)
    if not certificates:
        raise RuntimeError("the proxy TLS handshake returned no certificates")
    _write_private_text(output_dir / "discovered-chain.pem", "".join(certificates))
    return certificates


def _metadata_value(output: str, name: str) -> str:
    prefix = f"{name}=".lower()
    for line in output.splitlines():
        if line.lower().startswith(prefix):
            return line.split("=", 1)[1].strip()
    raise RuntimeError(f"openssl did not return certificate {name}")


def inspect_pem_certificate(pem: str, work_dir: Path, index: int) -> CertificateInfo:
    cert_path = work_dir / f"certificate-{index:02d}.pem"
    _write_private_text(cert_path, pem)
    metadata_command = [
        "openssl",
        "x509",
        "-in",
        str(cert_path),
        "-noout",
        "-subject",
        "-issuer",
        "-dates",
        "-fingerprint",
        "-sha256",
    ]
    metadata = subprocess.run(
        metadata_command,
        capture_output=True,
        text=True,
        check=False,
    )
    if metadata.returncode != 0:
        raise RuntimeError("openssl could not parse a discovered PEM certificate")
    constraints = subprocess.run(
        ["openssl", "x509", "-in", str(cert_path), "-noout", "-ext", "basicConstraints"],
        capture_output=True,
        text=True,
        check=False,
    )
    validity = subprocess.run(
        ["openssl", "x509", "-in", str(cert_path), "-noout", "-checkend", "0"],
        capture_output=True,
        text=True,
        check=False,
    )
    subject = _metadata_value(metadata.stdout, "subject")
    issuer = _metadata_value(metadata.stdout, "issuer")
    not_before = _metadata_value(metadata.stdout, "notBefore")
    not_after = _metadata_value(metadata.stdout, "notAfter")
    fingerprint = normalize_sha256(_metadata_value(metadata.stdout, "sha256 Fingerprint"))
    return CertificateInfo(
        pem=pem,
        subject=subject,
        issuer=issuer,
        not_before=not_before,
        not_after=not_after,
        sha256=fingerprint,
        is_ca="CA:TRUE" in constraints.stdout.replace(" ", ""),
        is_self_signed=subject == issuer,
        is_currently_valid=validity.returncode == 0,
    )


def inspect_pem_certificates(certificates: Sequence[str], work_dir: Path) -> list[CertificateInfo]:
    return [inspect_pem_certificate(pem, work_dir, index) for index, pem in enumerate(certificates, start=1)]


def select_discovered_root(certificates: Sequence[CertificateInfo]) -> CertificateInfo:
    candidates = [cert for cert in certificates if cert.is_ca and cert.is_self_signed and cert.is_currently_valid]
    if not candidates:
        raise RuntimeError("the discovered chain contains no valid self-signed root CA; use an approved CA file")
    if len(candidates) > 1:
        raise RuntimeError("the discovered chain contains multiple root CA candidates; use an approved CA file")
    return candidates[0]


def validate_approved_certificates(
    certificates: Sequence[CertificateInfo],
    expected_sha256: str | None,
) -> None:
    if not certificates:
        raise ValueError("approved CA file contains no PEM certificates")
    if any(not cert.is_ca for cert in certificates):
        raise ValueError("approved CA file must contain CA certificates only")
    if any(not cert.is_currently_valid for cert in certificates):
        raise ValueError("approved CA file contains an expired or not-yet-valid certificate")
    if expected_sha256 is not None:
        expected = normalize_sha256(expected_sha256)
        if all(cert.sha256 != expected for cert in certificates):
            raise ValueError("approved CA file does not match the expected SHA256 fingerprint")


def resolve_base_ca(explicit_path: str | None, environment: Mapping[str, str]) -> Path:
    candidates: list[str | None] = [explicit_path]
    candidates.extend(environment.get(name) for name in ("SSL_CERT_FILE", "REQUESTS_CA_BUNDLE", "CURL_CA_BUNDLE"))
    candidates.append(ssl.get_default_verify_paths().cafile)
    candidates.extend(["/etc/ssl/certs/ca-certificates.crt", "/etc/pki/tls/certs/ca-bundle.crt"])
    for candidate in candidates:
        if candidate:
            path = Path(candidate).expanduser().resolve()
            if path.is_file():
                return path
    raise FileNotFoundError("no readable base CA bundle was found; pass --base-ca")


def write_task_bundle(base_ca: Path, certificates: Sequence[CertificateInfo], output_dir: Path) -> Path:
    bundle_path = output_dir / "ca-bundle.pem"
    base_content = base_ca.read_text(encoding="ascii")
    additions = "".join(cert.pem for cert in certificates)
    _write_private_text(bundle_path, base_content.rstrip() + "\n" + additions)
    return bundle_path


def write_environment_file(bundle_path: Path, output_dir: Path) -> Path:
    env_path = output_dir / "ssl-env.sh"
    quoted_path = shlex.quote(str(bundle_path))
    content = "\n".join(
        [
            f"export SSL_CERT_FILE={quoted_path}",
            f"export REQUESTS_CA_BUNDLE={quoted_path}",
            f"export CURL_CA_BUNDLE={quoted_path}",
            f"export GIT_SSL_CAINFO={quoted_path}",
            f"export PIP_CERT={quoted_path}",
            "",
        ]
    )
    _write_private_text(env_path, content)
    return env_path


def _write_private_text(path: Path, content: str) -> None:
    path.write_text(content, encoding="utf-8")
    path.chmod(0o600)


def _write_json(path: Path, payload: Mapping[str, object]) -> None:
    _write_private_text(path, json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n")


def invalidate_active_artifacts(output_dir: Path) -> None:
    for name in ("ca-bundle.pem", "ssl-env.sh", "ssl-source.json"):
        (output_dir / name).unlink(missing_ok=True)


def _certificate_payload(certificates: Sequence[CertificateInfo]) -> list[dict[str, object]]:
    return [
        {
            "subject": cert.subject,
            "issuer": cert.issuer,
            "not_before": cert.not_before,
            "not_after": cert.not_after,
            "sha256": cert.sha256,
            "is_ca": cert.is_ca,
            "is_self_signed": cert.is_self_signed,
        }
        for cert in certificates
    ]


def prepare_bundle(args: argparse.Namespace, environment: Mapping[str, str]) -> dict[str, object]:
    output_dir = Path(args.output_dir).expanduser().resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    invalidate_active_artifacts(output_dir)
    proxy = resolve_proxy_config(environment)
    target = parse_target_url(args.target_url)
    base_ca = resolve_base_ca(args.base_ca, environment)

    with tempfile.TemporaryDirectory(prefix="inspect-", dir=output_dir) as temporary_dir:
        inspect_dir = Path(temporary_dir)
        if args.ca_file:
            ca_path = Path(args.ca_file).expanduser().resolve()
            if not ca_path.is_file():
                raise FileNotFoundError(f"approved CA file not found: {ca_path}")
            approved_pem = extract_pem_certificates(ca_path.read_text(encoding="ascii"))
            certificates = inspect_pem_certificates(approved_pem, inspect_dir)
            validate_approved_certificates(certificates, args.expected_sha256)
            source = "approved-ca-file"
        else:
            discovered = inspect_pem_certificates(discover_proxy_chain(proxy, target, output_dir), inspect_dir)
            root = select_discovered_root(discovered)
            candidate_path = output_dir / "proxy-ca-candidate.pem"
            _write_private_text(candidate_path, root.pem)
            if args.expected_sha256 is None:
                result: dict[str, object] = {
                    "status": "approval_required",
                    "candidate_ca": str(candidate_path),
                    "candidate_subject": root.subject,
                    "candidate_issuer": root.issuer,
                    "candidate_not_before": root.not_before,
                    "candidate_not_after": root.not_after,
                    "candidate_sha256": root.sha256,
                    "message": "Confirm the CA fingerprint, then rerun with --expected-sha256.",
                }
                _write_json(output_dir / "ssl-source.json", result)
                return result
            if root.sha256 != normalize_sha256(args.expected_sha256):
                raise ValueError("discovered root CA does not match the expected SHA256 fingerprint")
            certificates = [root]
            source = "proxy-discovery-with-approved-fingerprint"

    bundle_path = write_task_bundle(base_ca, certificates, output_dir)
    env_path = write_environment_file(bundle_path, output_dir)
    result = {
        "status": "ready",
        "source": source,
        "target_url": target.url,
        "proxy_endpoint": proxy.endpoint,
        "proxy_authentication": proxy.username is not None,
        "proxy_source_env": proxy.source_env,
        "base_ca": str(base_ca),
        "ca_bundle": str(bundle_path),
        "environment_file": str(env_path),
        "certificates": _certificate_payload(certificates),
    }
    _write_json(output_dir / "ssl-source.json", result)
    return result


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", required=True, help="Task-scoped directory for CA artifacts.")
    parser.add_argument("--target-url", default="https://github.com", help="HTTPS target used for proxy discovery.")
    parser.add_argument("--base-ca", help="Existing public CA bundle to extend.")
    parser.add_argument("--ca-file", help="User- or enterprise-approved CA PEM file.")
    parser.add_argument("--expected-sha256", help="Approved CA SHA256 fingerprint, with or without colons.")
    return parser


def main() -> int:
    args = build_parser().parse_args()
    try:
        result = prepare_bundle(args, os.environ)
    except (OSError, RuntimeError, ValueError, subprocess.TimeoutExpired) as exc:
        print(json.dumps({"status": "error", "error": str(exc)}, ensure_ascii=False, sort_keys=True), file=sys.stderr)
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
