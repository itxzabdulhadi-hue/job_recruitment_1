#!/usr/bin/env python3
"""Jooble connectivity check — standalone diagnostic.

Reads JOOBLE_API_KEY from your .env, sends one real search request to Jooble,
and prints the HTTP status plus the raw response body.

It never prints the API key: the key is redacted from the URL, the body and any
error text before anything reaches the screen.

    python jooble_check.py
    py -3 jooble_check.py
    python jooble_check.py --timeout 30       # slow link
    python jooble_check.py --insecure         # ONLY to prove a TLS-intercepting proxy

This script does not import the application, touch the database, change provider
settings, or modify any record. It makes exactly one HTTPS request.

Exit codes:
    0   HTTP 200 received      -> connectivity and credentials work
    2   no HTTP response       -> DNS / TLS / connection / timeout problem
    3   HTTP response, not 200 -> e.g. 403 invalid or exhausted API key
    4   configuration problem  -> no .env, or no key in it
"""

import argparse
import json
import os
import platform
import socket
import ssl
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

# Jooble takes the key in the URL path: POST https://jooble.org/api/<KEY>
JOOBLE_API_BASE = "https://jooble.org/api"
KEYWORDS = "Junior Software Developer"
LOCATION = "Lahore"
REDACTED = "<REDACTED>"


# --------------------------------------------------------------------------
# .env loading
# --------------------------------------------------------------------------
def parse_env_file(path):
    """Parse KEY=VALUE lines. Handles comments, quotes and a UTF-8 BOM
    (Notepad on Windows adds one, which would otherwise corrupt the first key)."""
    values = {}
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as fh:
            for raw in fh:
                line = raw.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                if line.lower().startswith("export "):
                    line = line[7:]
                key, _, val = line.partition("=")
                key = key.strip()
                val = val.strip()
                if len(val) >= 2 and val[0] == val[-1] and val[0] in ("'", '"'):
                    val = val[1:-1]
                if key:
                    values[key] = val
    except FileNotFoundError:
        return None
    return values


def find_env_file():
    """Look next to this script first, then the current directory."""
    here = os.path.dirname(os.path.abspath(__file__))
    for candidate in (os.path.join(here, ".env"), os.path.join(os.getcwd(), ".env")):
        if os.path.isfile(candidate):
            return candidate
    return None


def resolve_api_key():
    """Environment variable wins; otherwise read .env. Returns (key, source, error)."""
    env_key = os.environ.get("JOOBLE_API_KEY", "").strip()
    if env_key:
        return env_key, "environment variable JOOBLE_API_KEY", None

    path = find_env_file()
    if not path:
        return None, None, (
            "No .env file found. Looked next to the script and in the current "
            "directory. Create .env from .env.example and set JOOBLE_API_KEY."
        )
    values = parse_env_file(path)
    if values is None:
        return None, None, f"Could not read {path}."
    key = (values.get("JOOBLE_API_KEY") or "").strip()
    if not key:
        return None, path, (
            f"JOOBLE_API_KEY is empty in {path}. "
            "Paste your key after 'JOOBLE_API_KEY=' (no quotes needed)."
        )
    return key, path, None


# --------------------------------------------------------------------------
# Redaction
# --------------------------------------------------------------------------
def redact(text, key):
    """Remove every trace of the key from arbitrary text."""
    if text is None:
        return ""
    text = str(text)
    if key:
        text = text.replace(key, REDACTED)
        # Some servers echo the path in escaped form.
        text = text.replace(urllib.parse.quote(key, safe=""), REDACTED)
    return text


def mask_description(key):
    """Describe the key without revealing any part of it."""
    return f"present, {len(key)} characters, value hidden"


# --------------------------------------------------------------------------
# The single request
# --------------------------------------------------------------------------
def run_check(key, keywords=KEYWORDS, location=LOCATION, base=JOOBLE_API_BASE,
              timeout=20, insecure=False):
    """POST one search. Returns a dict; never raises for network failures."""
    result = {
        "url_shown": f"{base}/{REDACTED}",
        "payload": {"keywords": keywords, "location": location},
        "status": None,
        "body": "",
        "error": None,
        "error_kind": None,
        "elapsed": 0.0,
        "headers": {},
    }

    url = f"{base}/{key}"
    data = json.dumps(result["payload"]).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "JobPlacement-JoobleCheck/1.0",
        },
    )

    context = ssl.create_default_context()
    if insecure:
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE

    start = time.time()
    try:
        with urllib.request.urlopen(req, timeout=timeout, context=context) as resp:
            result["status"] = resp.status
            result["headers"] = dict(resp.headers.items())
            result["body"] = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        # A real HTTP response we can inspect (403, 422, 500 ...).
        result["status"] = exc.code
        result["headers"] = dict(exc.headers.items()) if exc.headers else {}
        try:
            result["body"] = exc.read().decode("utf-8", "replace")
        except Exception:
            result["body"] = ""
        result["error"] = f"HTTP {exc.code} {exc.reason}"
        result["error_kind"] = "http"
    except urllib.error.URLError as exc:
        reason = exc.reason
        result["error"] = str(reason)
        if isinstance(reason, TimeoutError) or isinstance(reason, socket.timeout):
            result["error_kind"] = "timeout"
        elif isinstance(reason, ssl.SSLError) or "SSL" in str(reason) or "CERTIFICATE" in str(reason):
            result["error_kind"] = "tls"
        else:
            result["error_kind"] = "network"
    except TimeoutError as exc:
        result["error"] = f"timed out after {timeout}s ({exc})"
        result["error_kind"] = "timeout"
    except ssl.SSLError as exc:
        result["error"] = f"TLS/SSL failure: {exc}"
        result["error_kind"] = "tls"
    except Exception as exc:  # noqa: BLE001 - diagnostic script: report anything
        name = type(exc).__name__
        result["error"] = f"{name}: {exc}"
        result["error_kind"] = "timeout" if "timed out" in str(exc).lower() else "other"

    result["elapsed"] = time.time() - start
    return result


# --------------------------------------------------------------------------
# Reporting
# --------------------------------------------------------------------------
def explain(result):
    """Human-readable diagnosis for the failure modes seen in practice."""
    status, kind = result["status"], result["error_kind"]
    if status == 200:
        return ("[OK]    Jooble answered HTTP 200. Network path and API key are usable.",
                "parse")
    if status in (401, 403):
        return ("[FAIL]  Jooble rejected the API key (or the key has no quota left). "
                "Regenerate it at https://jooble.org/api/about and update .env.", "auth")
    if status == 422:
        return ("[FAIL]  Jooble understood the request but rejected the parameters. "
                "Check the keywords/location values.", "params")
    if status is not None and 500 <= status < 600:
        return "[FAIL]  Jooble server error. Retry later.", "server"
    if status is not None:
        return f"[FAIL]  Unexpected HTTP {status}. See the raw body above.", "http"

    if kind == "timeout":
        return ("[FAIL]  No response before the timeout. "
                "Try: python jooble_check.py --timeout 60", "timeout")
    if kind == "tls":
        return ("[FAIL]  TLS handshake failed. Usually a corporate proxy, antivirus HTTPS "
                "scanning, or an out-of-date certificate store. "
                "If you are certain the network is trusted, retry with --insecure to confirm "
                "the proxy is the cause.", "tls")
    if "CERTIFICATE_VERIFY_FAILED" in (result["error"] or ""):
        return ("[FAIL]  Certificate verification failed. Likely HTTPS interception "
                "(proxy/antivirus) or a missing root certificate.", "tls")
    if "Name or service not known" in (result["error"] or "") or \
       "getaddrinfo failed" in (result["error"] or ""):
        return ("[FAIL]  DNS lookup failed for jooble.org. No internet, a VPN/DNS blocker, "
                "or a hosts-file entry is preventing resolution.", "dns")
    if "Connection refused" in (result["error"] or ""):
        return "[FAIL]  Connection refused. A local firewall or proxy is blocking outbound 443.", "refused"
    return "[FAIL]  Could not reach jooble.org. See the error above.", "network"


def main():
    parser = argparse.ArgumentParser(
        description="Check Jooble connectivity using the key in your .env (key never printed).")
    parser.add_argument("--timeout", type=float, default=20.0,
                        help="seconds to wait for a response (default: 20)")
    parser.add_argument("--insecure", action="store_true",
                        help="skip TLS certificate verification (diagnostic only)")
    parser.add_argument("--keywords", default=KEYWORDS, help=f"default: {KEYWORDS!r}")
    parser.add_argument("--location", default=LOCATION, help=f"default: {LOCATION!r}")
    args = parser.parse_args()

    # Windows consoles default to a legacy code page; make sure output never
    # crashes on a non-ASCII character in Jooble's response.
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):
            pass

    print("=" * 68)
    print(" Jooble connectivity check")
    print("=" * 68)
    print(f" Script        : {os.path.abspath(__file__)}")
    print(f" Python        : {platform.python_version()} on {platform.system()} {platform.release()}")
    print(f" Endpoint      : {JOOBLE_API_BASE}/{REDACTED}")
    print(f" Payload       : keywords={args.keywords!r} location={args.location!r}")

    key, source, problem = resolve_api_key()
    if problem:
        print(f"\n[FAIL]  {problem}")
        print("\nResult: configuration problem - nothing was sent to Jooble.")
        return 4

    print(f" API key       : {mask_description(key)}")
    print(f" Key source    : {source}")
    if args.insecure:
        print(" TLS           : certificate verification DISABLED (--insecure)")
    print()

    result = run_check(key, args.keywords, args.location,
                       timeout=args.timeout, insecure=args.insecure)

    # Everything printed from here is redacted.
    if result["status"] is not None:
        print(f"HTTP status    : {result['status']}")
    else:
        print("HTTP status    : none (no response received)")

    ctype = ""
    for name, value in result["headers"].items():
        if name.lower() == "content-type":
            ctype = value
            break
    if ctype:
        print(f"Content-Type   : {ctype}")
    print(f"Elapsed        : {result['elapsed']:.2f}s")

    if result["error"]:
        print(f"\nConnection error:\n  {redact(result['error'], key)}")

    body = result["body"] or ""
    print(f"\nRaw response body ({len(body)} bytes):")
    print("-" * 68)
    if body:
        # Print verbatim, redacted, so the user sees exactly what Jooble sent.
        print(redact(body, key))
    else:
        print("(empty - no body was received)")
    print("-" * 68)

    # If Jooble returned JSON, summarise the job count (still without leaking anything).
    if body.strip():
        try:
            parsed = json.loads(body)
            if isinstance(parsed, dict):
                jobs = parsed.get("jobs")
                if isinstance(jobs, list):
                    print(f"Parsed JSON    : dict with {len(jobs)} job(s) in 'jobs'"
                          f"{', totalCount=' + str(parsed['totalCount']) if 'totalCount' in parsed else ''}")
                else:
                    keys = ", ".join(list(parsed)[:8]) or "(no keys)"
                    print(f"Parsed JSON    : dict, keys: {keys}")
        except json.JSONDecodeError:
            print("Parsed JSON    : response is not JSON")
    else:
        print("Parsed JSON    : nothing to parse")

    verdict, kind = explain(result)
    print(f"\n{verdict}")
    print()
    return {"parse": 0, "auth": 3, "params": 3, "http": 3, "server": 3}.get(kind, 2)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        print("\nInterrupted.")
        sys.exit(130)
