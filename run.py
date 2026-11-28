#!/usr/bin/env python3
"""Start the Job Placement & CV Management System.

    python3 run.py            # http://localhost:8000
    PORT=9000 python3 run.py
"""
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, BASE)


def load_env():
    """Load .env (simple KEY=VALUE parser, no external deps)."""
    for name in (".env", ".env.local"):
        path = os.path.join(BASE, name)
        if not os.path.exists(path):
            continue
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                if k and (v or k not in os.environ):
                    os.environ.setdefault(k, v)


def main():
    load_env()
    # Line-buffer stdout so the banner and request log appear immediately when
    # output is piped (previews, `| tee`, systemd, Docker).
    try:
        sys.stdout.reconfigure(line_buffering=True)
    except Exception:
        pass
    os.chdir(BASE)
    from backend.api import run
    host = os.environ.get("HOST", "0.0.0.0")
    port = int(os.environ.get("PORT", "8000"))
    print("=" * 62)
    print(" AI-Powered Job Placement & CV Management System")
    print("=" * 62)
    print(f" URL:   http://localhost:{port}")
    print(f" Admin: {os.environ.get('ADMIN_EMAIL', 'admin@example.com')}")
    print("=" * 62)
    run(host=host, port=port)


if __name__ == "__main__":
    main()
