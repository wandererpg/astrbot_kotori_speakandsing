"""Entrypoint to launch Voice Studio FastAPI server cleanly."""

import os
import sys

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)
os.chdir(ROOT_DIR)

from kotori_studio.backend.app import run_server

if __name__ == "__main__":
    run_server()
