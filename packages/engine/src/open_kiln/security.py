"""Explicit network and local-path boundaries for connectors and models."""
import ipaddress
import os
import re
import socket
from contextvars import ContextVar
from urllib.parse import urlparse
import httpx

MAX_BYTES = 25 * 1024 * 1024


def destination(url, local_model=False):
    parsed = urlparse(url)
    if parsed.scheme not in ('http', 'https') or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError('Only HTTP(S) URLs without embedded credentials are allowed')
    host = parsed.hostname.lower()
    trusted = {v.strip().lower() for v in os.getenv('OPEN_KILN_ALLOWED_HOSTS', '').split(',') if v.strip()}
    try:
        addresses = {x[4][0] for x in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == 'https' else 80), type=socket.SOCK_STREAM)}
    except OSError:
        raise ValueError('Network host could not be resolved') from None
    for address in addresses:
        ip = ipaddress.ip_address(address)
        if host in trusted or local_model and ip.is_loopback:
            continue
        if not ip.is_global:
            raise ValueError('Private, loopback, link-local and reserved network destinations are blocked; trusted hosts require OPEN_KILN_ALLOWED_HOSTS')
    # Connect to the checked IP. Preserve original Host and TLS certificate name.
    address = sorted(addresses)[0]
    checked = str(httpx.URL(url).copy_with(host=address))
    return checked, parsed.netloc, host


def check_url(url, local_model=False):
    destination(url, local_model)
    return url


def request_json(url, method='GET', body=None, headers=None, local_model=False):
    checked_url, host_header, server_name = destination(url, local_model)
    request_headers = {k: v for k, v in (headers or {}).items() if k.lower() != 'host'}
    request_headers['Host'] = host_header
    try:
        with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
            with client.stream(method, checked_url, json=body if method != 'GET' else None, headers=request_headers, extensions={'sni_hostname': server_name}) as response:
                if 300 <= response.status_code < 400:
                    raise ValueError('Redirect blocked; configure the final URL directly')
                response.raise_for_status()
                chunks, size = [], 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > MAX_BYTES:
                        raise ValueError('Network response exceeds 25 MiB limit')
                    chunks.append(chunk)
                data = b''.join(chunks)
                return data, response.headers.get('content-type', '')
    except httpx.HTTPStatusError as e:
        raise ValueError(f'External service returned HTTP {e.response.status_code}') from None
    except httpx.HTTPError:
        raise ValueError('External service connection failed or timed out') from None


# A hosted application can resolve connector references against the authenticated
# workspace vault. JobRunner propagates the request context to its executor.
connector_secret_resolver = ContextVar('connector_secret_resolver', default=None)


def env_value(reference):
    if not isinstance(reference, str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', reference):
        raise ValueError('Secret environment reference must be an environment variable name')
    resolve = connector_secret_resolver.get()
    value = resolve(reference) if resolve is not None else os.getenv(reference)
    if not value:
        raise ValueError(f'Required environment variable {reference} is not configured')
    return value


def source_headers(config):
    headers = {}
    configured = config.get('headers', {})
    if not isinstance(configured, dict) or any(not isinstance(k, str) or not isinstance(v, str) for k, v in configured.items()):
        raise ValueError('Source headers must map header names to string values or environment references')
    for name, value in configured.items():
        if isinstance(value, str) and value.startswith('${') and value.endswith('}'):
            headers[name] = env_value(value[2:-1])
        elif name.lower() not in ('accept', 'content-type', 'user-agent', 'if-none-match', 'if-modified-since'):
            raise ValueError('Authentication and custom headers must use ${ENVIRONMENT_VARIABLE} references')
        else:
            headers[name] = str(value)
    return headers


def local_path(path):
    from pathlib import Path
    if os.getenv('OPEN_KILN_CLOUD', '').lower() in ('1', 'true', 'yes'):
        raise ValueError('Host SQLite paths are disabled in cloud mode; upload a SQLite file instead')
    try:
        candidate = Path(path).expanduser().resolve(strict=True)
    except (OSError, TypeError, ValueError):
        raise ValueError('SQLite source path is not an accessible regular file') from None
    if not candidate.is_file():
        raise ValueError('SQLite source must be a regular file')
    roots = os.getenv('OPEN_KILN_ALLOWED_PATHS', '')
    if roots and not any(candidate.is_relative_to(Path(root).expanduser().resolve()) for root in roots.split(os.pathsep) if root):
        raise ValueError('SQLite path is outside configured allowed roots')
    return candidate
