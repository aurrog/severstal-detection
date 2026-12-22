"""Record readiness probes and summarize observed and unobserved downtime."""

import argparse
import json
import os
import subprocess
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path


def services_ready(project, env_file):
    command = ["docker", "compose", "-p", project, "--env-file", env_file, "ps", "--format", "json"]
    result = subprocess.run(command, capture_output=True, text=True, timeout=5, check=True)
    if result.stdout.lstrip().startswith("["):
        services = json.loads(result.stdout)
    else:
        services = [json.loads(line) for line in result.stdout.splitlines() if line.strip()]
    health = {service["Service"]: service.get("Health") for service in services}
    return all(health.get(name) == "healthy" for name in ("line-1", "line-2", "worker"))


def probe(url, log, project, env_file):
    request = urllib.request.Request(f"{url.rstrip('/')}/health", headers={
        "Authorization": f"Bearer {os.environ['API_PROBE_TOKEN']}",
    })
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            healthy = response.status == 200 and json.load(response).get("ready") is True
        if healthy and project:
            healthy = services_ready(project, env_file)
    except (OSError, ValueError, subprocess.SubprocessError):
        healthy = False
    with log.open("a", encoding="utf-8") as handle:
        handle.write(json.dumps({"at": datetime.now(UTC).isoformat(), "ready": healthy}) + "\n")


def summarize(log, year, interval):
    start, end = datetime(year, 1, 1, tzinfo=UTC), datetime(year + 1, 1, 1, tzinfo=UTC)
    end = min(end, datetime.now(UTC))
    rows = [json.loads(line) for line in log.read_text().splitlines() if line.strip()]
    states = sorted((datetime.fromisoformat(row["at"]), row["ready"]) for row in rows)
    up = down = 0.0
    for index, (at, ready) in enumerate(states):
        following = states[index + 1][0] if index + 1 < len(states) else end
        allowance = interval + max(2, interval // 10)
        until = min(following, at + timedelta(seconds=allowance), end)
        seconds = max(0, (until - max(at, start)).total_seconds())
        if ready:
            up += seconds
        else:
            down += seconds
    unobserved = max(0, (end - start).total_seconds() - up - down)
    print(json.dumps({"year_utc": year, "uptime_seconds": up, "downtime_seconds": down,
                      "unobserved_seconds": unobserved, "observed_downtime_within_budget": down <= 18_000,
                      "year_verified": end.year > year and unobserved < 0.001 and down <= 18_000}))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    record = commands.add_parser("probe")
    record.add_argument("url")
    record.add_argument("log", type=Path)
    record.add_argument("--project")
    record.add_argument("--env-file", default=".env.mvp")
    report = commands.add_parser("report")
    report.add_argument("log", type=Path)
    report.add_argument("--year", type=int, required=True)
    report.add_argument("--interval", type=int, default=60)
    args = parser.parse_args()
    if args.action == "probe":
        probe(args.url, args.log, args.project, args.env_file)
    else:
        if args.interval <= 0:
            parser.error("Probe interval must be positive")
        summarize(args.log, args.year, args.interval)


if __name__ == "__main__":
    main()
