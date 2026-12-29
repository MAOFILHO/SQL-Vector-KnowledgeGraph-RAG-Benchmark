"""Run docker compose with the values from config.yaml, e.g. `python -m src.containers up -d`."""

import os
import subprocess
import sys

from src.config import ROOT, load_config


def main() -> int:
    postgres = load_config().postgres
    values = {
        "POSTGRES_DB": postgres.database,
        "POSTGRES_USER": postgres.admin_user,
        "POSTGRES_PASSWORD": postgres.admin_password,
        "POSTGRES_PORT": str(postgres.port),
    }
    command = ["docker", "compose", *sys.argv[1:]]
    return subprocess.run(command, cwd=ROOT, env=os.environ | values, check=False).returncode


if __name__ == "__main__":
    sys.exit(main())
