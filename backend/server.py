"""Entry point: python -m backend.server"""
import os
from .api import run

if __name__ == "__main__":
    run(host=os.environ.get("HOST", "0.0.0.0"), port=int(os.environ.get("PORT", "8000")))
