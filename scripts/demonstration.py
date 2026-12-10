"""Rebuild and populate the isolated local SteelVision demonstration stack."""

import argparse
import json
import os
import subprocess
from datetime import datetime, timedelta, timezone
from http.cookiejar import CookieJar
from pathlib import Path
from time import monotonic, sleep
from urllib.error import URLError
from urllib.parse import urlencode
from urllib.request import HTTPCookieProcessor, ProxyHandler, Request, build_opener
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
PROJECT = "steelvision-demonstration"
ENV_FILE = ROOT / ".env.mvp.example"
DEMO_ACCOUNTS = {
    "engineer": {"username": "engineer", "password": "local-engineer-demo"},
    "manager": {"username": "manager", "password": "local-manager-demo"},
}
DURATIONS = {"line-1": 10, "line-2": 15}


def signed_in(origin, credentials):
    client = build_opener(ProxyHandler({}), HTTPCookieProcessor(CookieJar()))

    def call(path, *, body=None, request_key=None):
        headers = {"Origin": origin}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        if request_key is not None:
            headers["Idempotency-Key"] = request_key
        request = Request(f"{origin}/api{path}", data=data, headers=headers)
        with client.open(request, timeout=10) as response:
            return json.load(response)

    call("/session", body=credentials)
    return call


def populate(origin, env):
    admin = signed_in(origin, {"username": env["ADMIN_USERNAME"], "password": env["ADMIN_PASSWORD"]})
    directory = admin("/admin/users")
    usernames = {account["username"] for account in directory["users"]}
    for role, credentials in DEMO_ACCOUNTS.items():
        if credentials["username"] not in usernames:
            admin("/admin/users", body={**credentials, "role": role, "line_ids": list(DURATIONS)})

    manager = signed_in(origin, DEMO_ACCOUNTS["manager"])
    recent = datetime.now(timezone.utc) - timedelta(days=28)
    report = manager("/analytics?" + urlencode({"received_from": recent.isoformat()}))
    populated = {line["line_id"] for line in report["lines"] if line["completed"]}
    if populated.issuperset(DURATIONS):
        return

    operator = signed_in(origin, {
        "username": env["OPERATOR_ONE_USERNAME"], "password": env["OPERATOR_ONE_PASSWORD"],
    })
    assigned = {line["line_id"]: line for line in operator("/lines")}
    started = {}
    for line_id, seconds in DURATIONS.items():
        if line_id not in populated:
            active = assigned[line_id]["active_run"]
            run = active or operator(f"/lines/{line_id}/runs", body={"duration_seconds": seconds},
                                     request_key=str(uuid4()))
            started[line_id] = run["run_id"]

    print("Ожидаем результаты обработки демонстрационных кадров…", flush=True)
    deadline = monotonic() + 60
    while started and monotonic() < deadline:
        for line_id, run_id in list(started.items()):
            run = operator(f"/runs/{run_id}")
            counts = run["counts"]
            if run["status"] in {"starting", "running", "stopping"} or counts["queued"] or counts["processing"]:
                continue
            if run["status"] not in {"completed", "stopped"} or not counts["completed"] or counts["failed"]:
                raise RuntimeError(f"{line_id}: запуск {run['status']}, итог обработки {counts}")
            print(f"{line_id}: обработано {counts['completed']}", flush=True)
            del started[line_id]
        if started:
            sleep(1)
    if started:
        raise RuntimeError(f"Не дождались обработки: {', '.join(started)}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("up", "down"), nargs="?", default="up")
    parser.add_argument("--port", type=int, default=18080)
    args = parser.parse_args()
    if not 1024 <= args.port <= 65535:
        parser.error("Порт должен быть между 1024 и 65535.")

    origin = f"http://localhost:{args.port}"
    defaults = dict(line.split("=", 1) for line in ENV_FILE.read_text().splitlines() if line and not line.startswith("#"))
    env = {
        **os.environ,
        **defaults,
        "PUBLIC_ORIGIN": origin,
        "COOKIE_SECURE": "0",
        "API_BIND": "127.0.0.1",
        "API_PORT": str(args.port),
        "STEELVISION_RUNTIME_IMAGE": "steelvision-demonstration-runtime:local",
        "STEELVISION_WEB_IMAGE": "steelvision-demonstration-web:local",
        "ORT_EXECUTION_PROVIDER": "CPUExecutionProvider",
        "LINE_INTERVAL_SECONDS": "2.5",
        "LINE_1_IMAGES": str(ROOT / "demonstration/line-1"),
        "LINE_2_IMAGES": str(ROOT / "demonstration/line-2"),
    }
    compose = ["docker", "compose", "-f", "compose.yaml", "-p", PROJECT, "--env-file", str(ENV_FILE)]
    if args.action == "down":
        subprocess.run([*compose, "down"], cwd=ROOT, env=env, check=True)
        return

    subprocess.run([*compose, "up", "--build", "--wait", "--wait-timeout", "120"], cwd=ROOT, env=env, check=True)
    try:
        populate(origin, env)
    except (URLError, KeyError, RuntimeError) as error:
        parser.exit(1, f"Демонстрационные данные не подготовлены. Проверьте стенд и повторите up. {error}\n")
    print(f"Демонстрационный стенд: {origin}/")


if __name__ == "__main__":
    main()
