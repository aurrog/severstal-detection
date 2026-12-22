"""Acceptance checks that communicate with a dedicated SteelVision Compose stack."""

import argparse
import hashlib
import json
import os
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from statistics import median
from time import monotonic
from uuid import uuid4

import httpx

from .smoke_mvp import expect, start, wait_for


def client(stack, host):
    return stack.enter_context(httpx.Client(base_url=host, headers={"Origin": host}, timeout=15))


def login(http, credentials):
    return expect(http.post("/api/session", json=credentials), 200).json()


def credentials(prefix):
    return {field.lower(): os.environ[f"{prefix}_{field}"] for field in ("USERNAME", "PASSWORD")}


def retrieve(http, frame_url, *, timeout=10):
    return wait_for(lambda: expect(http.get(frame_url), 200).json(),
                    lambda frame: frame["inspection"]["status"] in {"completed", "failed"}, timeout=timeout)


def upload(http, path, *, data=None):
    acknowledgment = expect(http.post(
        "/api/uploads", headers={"Idempotency-Key": str(uuid4())}, data=data,
        files={"file": (path.name, path.read_bytes())},
    ), 202).json()
    return f"/api/frames/{acknowledgment['frame_id']}"


def fingerprint(http, frame):
    image = expect(http.get(f"/api/frames/{frame['frame_id']}/image"), 200).content
    masks = [expect(http.get(mask["url"]), 200).content for mask in frame["inspection"]["masks"]]
    return [hashlib.sha256(content).hexdigest() for content in [image, *masks]]


def assert_compatible_result(frame):
    assert frame["inspection"]["status"] == "completed", frame["inspection"]
    assert frame["recommendation"] in {"no_defect", "review"}, frame


def exercise(args):
    with ExitStack() as stack:
        admin, operator, engineer, manager = [client(stack, args.url) for _ in range(4)]
        login(admin, credentials("ADMIN"))
        login(operator, credentials("OPERATOR_ONE"))

        for http, role in [(engineer, "engineer"), (manager, "manager")]:
            auth = {"username": f"acceptance-{role}-{uuid4().hex[:8]}", "password": uuid4().hex}
            expect(admin.post("/api/admin/users", json={**auth, "role": role, "line_ids": ["line-1"]}), 201)
            login(http, auth)
            if role == "engineer":
                engineer_login = auth
            else:
                manager_login = auth

        samples = []
        for name in ("LINE_1_IMAGES", "LINE_2_IMAGES"):
            samples.extend(path for path in sorted(Path(os.environ[name]).iterdir())
                           if path.suffix.lower() in {".jpg", ".jpeg", ".png"})
        assert samples, "Acceptance requires representative JPEG/PNG fixtures"

        catalog = wait_for(lambda: expect(admin.get("/api/admin/models"), 200).json(),
                           lambda data: all(data["active"].values()), timeout=45)
        baseline = catalog["active"]["classifier"]
        assert args.alternate != baseline and any(model["id"] == args.alternate for model in catalog["versions"])
        sample = samples[0]
        old = retrieve(operator, upload(operator, sample))
        assert old["inspection"]["model_version"] == baseline
        activate = "/api/admin/models/classifier/active"
        expect(operator.put(activate, json={"version_id": args.alternate}), 403, "admin_required")
        active = expect(admin.put(activate, json={"version_id": args.alternate}), 200).json()
        try:
            new = retrieve(operator, upload(operator, sample))
            assert_compatible_result(new)
            assert new["inspection"]["model_version"] == args.alternate
            assert new["inspection"]["threshold"] == active["threshold"]
            original = expect(operator.get(f"/api/frames/{old['frame_id']}"), 200).json()
            assert original["inspection"] == old["inspection"]
        finally:
            expect(admin.put(activate, json={"version_id": baseline}), 200)

        observed, reported, specimen = [], [], None
        for path in samples:
            started = monotonic()
            frame_url = upload(operator, path)
            frame = retrieve(operator, frame_url)
            assert_compatible_result(frame)
            assert frame["inspection"]["model_version"] == baseline
            if frame["inspection"]["segmentation_status"] == "completed":
                assert len(frame["inspection"]["masks"]) == 4
                for mask in frame["inspection"]["masks"]:
                    assert expect(operator.get(mask["url"]), 200).headers["content-type"] == "image/png"
                if any(mask["area_pixels"] for mask in frame["inspection"]["masks"]):
                    specimen = path
            observed.append(monotonic() - started)
            accepted = datetime.fromisoformat(frame["received_at"])
            finished = datetime.fromisoformat(frame["inspection"]["finished_at"])
            reported.append((finished - accepted).total_seconds())
        assert specimen is not None, "At least one sample must produce a positive segmentation mask"
        assert max(observed) <= 5, observed
        assert max(reported) <= 5, reported

        run = expect(start(operator, "line-1", 30, str(uuid4())), 202).json()
        run_url = f"/api/runs/{run['run_id']}"
        batch = f"acceptance-{uuid4().hex}"
        try:
            wait_for(lambda: expect(operator.get(run_url), 200).json(), lambda row: row["status"] == "running")
            result = expect(operator.post(
                f"/internal/lines/line-1/runs/{run['run_id']}/frames",
                headers={"Authorization": f"Bearer {os.environ['LINE_1_CALLBACK_TOKEN']}"},
                files={"file": (specimen.name, specimen.read_bytes())},
                data={"sequence_no": "900", "batch_id": batch},
            ), 201).json()
            frame_url = f"/api/frames/{result['frame_id']}"
            frame = retrieve(engineer, frame_url)
            assert len(frame["inspection"]["masks"]) == 4 and frame["can_review"]
            expect(operator.put(f"{frame_url}/review", json={"expected_revision": 0, "decision": "no_defect"}),
                   403, "engineer_required")
            current = expect(engineer.put(f"{frame_url}/review", json={
                "expected_revision": 0, "decision": "confirmed_defect", "comment": "Контрольная проверка",
            }), 200).json()
            assert current["inspection"] == frame["inspection"]
            expect(engineer.put(f"{frame_url}/review", json={"expected_revision": 0, "decision": "no_defect"}),
                   409, "review_changed")
            rows = expect(manager.get("/api/journal", params={"batch_id": batch, "review_decision": "confirmed_defect"}), 200).json()
            assert [row["frame_id"] for row in rows] == [frame["frame_id"]]
        finally:
            expect(operator.post(f"{run_url}/stop"), 202)
            wait_for(lambda: expect(operator.get(run_url), 200).json(), lambda row: row["status"] == "stopped")

        def exported_events():
            events = expect(admin.get("/api/admin/audit", params={"limit": 100}), 200).json()
            return [event for event in events if event["subject"] == frame["frame_id"] and event["action"] == "engineering_review"
                    or event["action"] == "model_activated" and event["details"].get("version") in {baseline, args.alternate}]

        events = wait_for(exported_events, lambda rows: len(rows) >= 3 and all(row["mlflow_run_id"] for row in rows), timeout=45)
        state = {
            "engineer": engineer_login, "manager": manager_login, "run_id": run["run_id"],
            "frame_id": frame["frame_id"], "batch": batch, "fingerprint": fingerprint(engineer, frame),
            "positive_class": next(mask["class_id"] for mask in frame["inspection"]["masks"] if mask["area_pixels"]),
            "baseline_model": baseline, "mlflow_runs": [event["mlflow_run_id"] for event in events],
            "automatic_cycle": {"count": len(observed), "median_seconds": median(observed),
                                "max_seconds": max(observed), "max_server_seconds": max(reported)},
        }
        args.state.write_text(json.dumps(state), encoding="utf-8")
        print(json.dumps({"automatic_cycle": state["automatic_cycle"]}, indent=2))


def analytics(args):
    state = json.loads(args.state.read_text())
    with ExitStack() as stack:
        manager = client(stack, args.url)
        login(manager, state["manager"])
        now = datetime.now(UTC)
        params = {
            "batch_id": args.batch, "received_from": (now - timedelta(days=30)).isoformat(),
            "received_before": now.isoformat(), "class_id": 1,
        }
        elapsed = []
        for _ in range(5):
            started = monotonic()
            result = expect(manager.get("/api/analytics", params=params), 200).json()
            elapsed.append(monotonic() - started)
            assert len(result["lines"]) == 1
            assert result["lines"][0]["received"] == 10_000, result
            assert result["classes"][0] == {"class_id": 1, "count": 10_000}, result
        assert max(elapsed) <= 5, elapsed
        print(json.dumps({"analytics": {"rows": 10_000, "max_seconds": max(elapsed)}}))


def restored(args):
    state = json.loads(args.state.read_text())
    with ExitStack() as stack:
        engineer, admin = client(stack, args.url), client(stack, args.url)
        login(engineer, state["engineer"])
        login(admin, credentials("ADMIN"))
        frame = expect(engineer.get(f"/api/frames/{state['frame_id']}"), 200).json()
        assert frame["reviews"] and frame["inspection"]["masks"]
        assert fingerprint(engineer, frame) == state["fingerprint"]
        assert expect(admin.get("/api/admin/models"), 200).json()["active"]["classifier"] == state["baseline_model"]
        events = expect(admin.get("/api/admin/audit", params={"limit": 100}), 200).json()
        assert set(state["mlflow_runs"]) <= {row["mlflow_run_id"] for row in events}
        print("Restored database, engineer decision, model profile, original and four masks verified")


def queued(args):
    with ExitStack() as stack:
        operator, admin = client(stack, args.url), client(stack, args.url)
        login(operator, credentials("OPERATOR_ONE"))
        login(admin, credentials("ADMIN"))
        state = json.loads(args.state.read_text())
        sample = next(path for path in sorted(Path(os.environ["LINE_1_IMAGES"]).iterdir())
                      if path.suffix.lower() in {".jpg", ".jpeg", ".png"})
        frame_url = upload(operator, sample)
        pending = expect(operator.get(frame_url), 200).json()
        assert pending["inspection"]["status"] == "queued"
        assert pending["inspection"]["model_version"] == state["baseline_model"]
        expect(admin.put("/api/admin/models/classifier/active", json={"version_id": args.alternate}), 200)
        state["queued_url"] = frame_url
        args.state.write_text(json.dumps(state), encoding="utf-8")


def recovered(args):
    with ExitStack() as stack:
        operator, admin = client(stack, args.url), client(stack, args.url)
        login(operator, credentials("OPERATOR_ONE"))
        login(admin, credentials("ADMIN"))
        state = json.loads(args.state.read_text())
        try:
            frame = retrieve(operator, state["queued_url"], timeout=25)
            assert_compatible_result(frame)
            assert frame["inspection"]["model_version"] == state["baseline_model"]
        finally:
            expect(admin.put("/api/admin/models/classifier/active", json={"version_id": state["baseline_model"]}), 200)
        print("Queued job kept its classifier version across activation and worker restart")


def mlflow_offline(args):
    with ExitStack() as stack:
        operator, admin = client(stack, args.url), client(stack, args.url)
        login(operator, credentials("OPERATOR_ONE"))
        login(admin, credentials("ADMIN"))
        state = json.loads(args.state.read_text())
        created = expect(admin.post("/api/admin/users", json={
            "username": f"acceptance-offline-{uuid4().hex[:8]}", "password": uuid4().hex,
            "role": "engineer", "line_ids": [],
        }), 201).json()
        events = expect(admin.get("/api/admin/audit"), 200).json()
        event = next(row for row in events if row["subject"] == created["id"])
        assert event["mlflow_run_id"] is None
        sample = next(path for path in sorted(Path(os.environ["LINE_1_IMAGES"]).iterdir())
                      if path.suffix.lower() in {".jpg", ".jpeg", ".png"})
        assert_compatible_result(retrieve(operator, upload(operator, sample)))
        state["outage_event"] = event["id"]
        args.state.write_text(json.dumps(state), encoding="utf-8")


def mlflow_recovered(args):
    with ExitStack() as stack:
        admin = client(stack, args.url)
        login(admin, credentials("ADMIN"))
        state = json.loads(args.state.read_text())
        event_id = state["outage_event"]
        event = wait_for(lambda: next((row for row in expect(admin.get("/api/admin/audit"), 200).json()
                                      if row["id"] == event_id), None), lambda row: row and row["mlflow_run_id"], timeout=45)
        state["mlflow_runs"].append(event["mlflow_run_id"])
        args.state.write_text(json.dumps(state), encoding="utf-8")
        print("Inference continued with MLflow stopped and the audit event was exported after restart")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = {
        "exercise": exercise, "analytics": analytics, "restored": restored, "queued": queued,
        "recovered": recovered, "mlflow_offline": mlflow_offline, "mlflow_recovered": mlflow_recovered,
    }
    parser.add_argument("check", choices=checks.keys())
    parser.add_argument("--url", required=True)
    parser.add_argument("--state", type=Path, required=True)
    parser.add_argument("--alternate")
    parser.add_argument("--batch")
    args = parser.parse_args()
    checks[args.check](args)


if __name__ == "__main__":
    main()
