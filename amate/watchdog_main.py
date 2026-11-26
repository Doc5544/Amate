"""Entry point for the watchdog service."""
import os
import psycopg
from .watchdog import run

if __name__ == "__main__":
    run(lambda: psycopg.connect(os.environ["AMATE_DATABASE_URL"]))
