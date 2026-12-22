"""Create a consistent Compose snapshot or restore it in a fresh project."""

import argparse
import hashlib
import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic

VOLUMES = ("originals", "masks", "model-versions", "mlflow-data")
WRITERS = ("line-1", "line-2", "api", "worker", "mlflow")
TAR_IMAGE = "python:3.14-slim-bookworm"


def run(command, **kwargs):
    return subprocess.run(command, check=True, **kwargs)


def compose(args, *command):
    return ["docker", "compose", "-p", args.project, "--env-file", args.env_file, *command]


def prepare(args):
    config = json.loads(run(compose(args, "config", "--format", "json"), capture_output=True).stdout)
    return {key: config["volumes"][key]["name"] for key in ("db-data", *VOLUMES)}


def checksum(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def volume_archive(volume, path, *, restore=False):
    mode = "" if restore else ",readonly"
    command = ["docker", "run", "--rm", "-i", "--network", "none",
               "--mount", f"type=volume,source={volume},target=/volume{mode}", TAR_IMAGE]
    if restore:
        with path.open("rb") as handle:
            run([*command, "python", "-c",
                 "import sys,tarfile; tarfile.open(fileobj=sys.stdin.buffer,mode='r|gz')"
                 ".extractall('/volume',filter='data')"], stdin=handle)
    else:
        with path.open("wb") as handle:
            run([*command, "tar", "-C", "/volume", "-czf", "-", "."], stdout=handle)


def backup(args):
    volumes = prepare(args)
    active = set(run(compose(args, "ps", "--status", "running", "--services"),
                     capture_output=True, text=True).stdout.split())
    if "db" not in active:
        raise SystemExit("The source PostgreSQL service must be running")
    if args.path.exists():
        raise SystemExit("Choose a new backup directory")

    args.path.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(prefix="steelvision-snapshot-", dir=args.path.parent) as temp:
        staging = Path(temp) / "snapshot"
        staging.mkdir()
        writers = [service for service in WRITERS if service in active]
        try:
            if writers:
                run(compose(args, "stop", *writers))
            with (staging / "postgres.dump").open("wb") as handle:
                run(compose(args, "exec", "-T", "db", "pg_dump", "-U", "steelvision", "-d", "steelvision", "-Fc"),
                    stdout=handle)
            for name in VOLUMES:
                volume_archive(volumes[name], staging / f"{name}.tar.gz")
            manifest = {path.name: checksum(path) for path in staging.iterdir()}
            (staging / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        finally:
            if writers:
                run(compose(args, "start", *writers))
        staging.rename(args.path)
    print(f"Snapshot created at {args.path}")


def restore(args):
    started = monotonic()
    volumes = prepare(args)
    expected = {"postgres.dump", *(f"{name}.tar.gz" for name in VOLUMES)}
    manifest = json.loads((args.path / "manifest.json").read_text())
    if set(manifest) != expected or any(checksum(args.path / name) != digest for name, digest in manifest.items()):
        raise SystemExit("Snapshot checksum verification failed")
    containers = run(compose(args, "ps", "-aq"), capture_output=True, text=True).stdout
    existing = set(run(["docker", "volume", "ls", "--format", "{{.Name}}"],
                       capture_output=True, text=True).stdout.split())
    if containers.strip() or existing.intersection(volumes.values()):
        raise SystemExit("Restore requires a new project with fresh volumes")

    run(compose(args, "create", "--no-build"))
    run(compose(args, "up", "-d", "--wait", "db"))
    with (args.path / "postgres.dump").open("rb") as handle:
        run(compose(args, "exec", "-T", "db", "pg_restore", "--exit-on-error", "--no-owner",
                    "-U", "steelvision", "-d", "steelvision"), stdin=handle)
    for name in VOLUMES:
        volume_archive(volumes[name], args.path / f"{name}.tar.gz", restore=True)
    run(compose(args, "up", "--wait", "--wait-timeout", "120"))
    elapsed = monotonic() - started
    print(json.dumps({"restore_seconds": elapsed}))
    if elapsed > 1800:
        raise SystemExit("Restoration exceeded 30 minutes")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=("backup", "restore"))
    parser.add_argument("--project", required=True)
    parser.add_argument("--env-file", default=".env.mvp")
    parser.add_argument("path", type=Path)
    args = parser.parse_args()
    os.umask(0o077)
    {"backup": backup, "restore": restore}[args.operation](args)


if __name__ == "__main__":
    main()
