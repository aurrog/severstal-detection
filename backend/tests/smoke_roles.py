"""Exercise account management, reports and forced segmentation on an isolated Compose stack."""

import os
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import uuid4

import httpx

from .smoke_mvp import expect, start, wait_for


def login(client, username, password, role):
    account = expect(client.post("/api/session", json={"username": username, "password": password}), 200).json()
    assert account["role"] == role
    return account


def main():
    host = os.getenv("API_URL", "http://localhost:8000")
    fixtures = sorted(Path(os.getenv("LINE_1_IMAGES", "./line_simulator/samples/line-1")).glob("*"))
    fixtures += sorted(Path(os.getenv("LINE_2_IMAGES", "./line_simulator/samples/line-2")).glob("*"))
    samples = [path for path in fixtures if path.suffix.lower() in {".jpg", ".jpeg", ".png"}]
    assert samples, "Prepare the line samples before running this check"

    today = datetime.now(UTC)
    suffix = uuid4().hex[:8]
    metadata = {"sheet_id": "sheet-smoke", "batch_id": f"batch-{suffix}", "captured_at": today.isoformat()}
    with ExitStack() as stack:
        def make_client():
            return stack.enter_context(httpx.Client(base_url=host, headers={"Origin": host}, timeout=15))

        admin = make_client()
        admin_account = login(admin, os.environ["ADMIN_USERNAME"], os.environ["ADMIN_PASSWORD"], "admin")
        directory = expect(admin.get("/api/admin/users"), 200).json()
        assert "password_hash" not in directory["users"][0]
        expect(admin.put(f"/api/admin/users/{admin_account['id']}/access", json={"role": "operator"}),
               409, "cannot_change_own_admin_role")
        expect(admin.delete(f"/api/admin/users/{admin_account['id']}"), 409, "cannot_delete_own_account")

        def create(role, lines, grant=False):
            credentials = {"username": f"{role}-{uuid4().hex[:8]}", "password": uuid4().hex}
            created = expect(admin.post("/api/admin/users", json={
                **credentials, "role": role, "line_ids": lines, "can_force_segmentation": grant,
            }), 201).json()
            client = make_client()
            account = login(client, **credentials, role=role)
            assert account["id"] == created["id"]
            return client, account, credentials

        operator, account, credentials = create("operator", ["line-1"])
        engineer, _, _ = create("engineer", ["line-1"])
        manager, _, _ = create("manager", ["line-1"])
        second, _, _ = create("operator", ["line-2"], grant=True)
        account_url = f"/api/admin/users/{account['id']}"
        expect(operator.get("/api/admin/users"), 403, "admin_required")
        expect(engineer.delete(account_url), 403, "admin_required")
        expect(engineer.get("/api/analytics"), 403, "manager_required")
        expect(start(engineer, "line-1", 10, str(uuid4())), 403, "operator_required")
        assert expect(admin.get("/api/journal"), 200).json() == []

        uploaded = []
        for sample in samples:
            upload = expect(operator.post(
                "/api/uploads", data=metadata, headers={"Idempotency-Key": str(uuid4())},
                files={"file": (sample.name, sample.read_bytes())},
            ), 202).json()
            url = f"/api/frames/{upload['frame_id']}"
            frame = wait_for(lambda: expect(operator.get(url), 200).json(),
                             lambda current: current["inspection"]["status"] == "completed")
            uploaded.append((sample, frame))
        below = next(frame for _, frame in uploaded if frame["inspection"]["segmentation_status"] == "skipped_below_threshold")
        strongest = max(uploaded, key=lambda item: item[1]["inspection"]["probability"])[0]
        url = f"/api/frames/{below['frame_id']}"
        assert below["captured_at"] and below["sheet_id"] == metadata["sheet_id"]
        expect(engineer.get(url), 404, "frame_not_found")
        expect(second.post(f"{url}/segmentation", headers={"Idempotency-Key": str(uuid4())}), 404, "frame_not_found")
        expect(operator.post(f"{url}/segmentation", headers={"Idempotency-Key": str(uuid4())}),
               403, "force_segmentation_forbidden")
        assert expect(manager.get("/api/journal", params={"batch_id": metadata["batch_id"]}), 200).json() == []

        access_url = f"{account_url}/access"
        expect(admin.put(access_url, json={"role": "operator", "line_ids": [], "can_force_segmentation": True}), 200)
        assert expect(operator.get("/api/lines"), 200).json() == []
        assert expect(operator.get(url), 200).json()["can_force_segmentation"] is True
        key = str(uuid4())
        def force(client, target):
            return client.post(f"{target}/segmentation", headers={"Idempotency-Key": key})

        expect(force(operator, url), 202)
        result = wait_for(lambda: expect(operator.get(url), 200).json(),
                          lambda current: current["inspection"]["segmentation_status"] == "completed")
        assert result["inspection"]["probability"] == below["inspection"]["probability"]
        assert result["inspection"]["classified_at"] == below["inspection"]["classified_at"]
        assert result["inspection"]["forced_segmentation_requested_at"]
        assert len(result["inspection"]["masks"]) == 4
        for mask in result["inspection"]["masks"]:
            assert expect(operator.get(mask["url"]), 200).headers["content-type"] == "image/png"
            expect(second.get(mask["url"]), 404, "frame_not_found")
        assert expect(force(operator, url), 202).json() == result
        different = next(frame for _, frame in uploaded if frame["frame_id"] != below["frame_id"])
        expect(force(operator, f"/api/frames/{different['frame_id']}"), 409, "idempotency_conflict")
        expect(admin.put(access_url, json={"role": "operator", "line_ids": ["line-1"], "can_force_segmentation": True}), 200)

        for client, line_id in ((operator, "line-1"), (second, "line-2")):
            run = expect(start(client, line_id, 10, str(uuid4())), 202).json()
            run_url = f"/api/runs/{run['run_id']}"
            wait_for(lambda: expect(client.get(run_url), 200).json(), lambda current: current["status"] == "running")
            token = os.environ[f"LINE_{line_id[-1]}_CALLBACK_TOKEN"]
            callback = f"/internal/lines/{line_id}/runs/{run['run_id']}/frames"
            registered = expect(client.post(
                callback, headers={"Authorization": f"Bearer {token}"}, data={**metadata, "sequence_no": "900"},
                files={"file": (strongest.name, strongest.read_bytes())},
            ), 201).json()
            if line_id == "line-1":
                line_frame_id = registered["frame_id"]
                expect(admin.delete(account_url), 409, "user_has_active_run")
            expect(client.post(f"{run_url}/stop"), 202)
            wait_for(lambda: expect(client.get(run_url), 200).json(), lambda current: current["status"] == "stopped")

        line_url = f"/api/frames/{line_frame_id}"
        line_frame = wait_for(lambda: expect(manager.get(line_url), 200).json(),
                              lambda current: current["inspection"]["status"] == "completed")
        expect(force(second, line_url), 404, "frame_not_found")
        params = {
            "batch_id": metadata["batch_id"], "sheet_id": metadata["sheet_id"], "status": "completed",
            "model_version": line_frame["inspection"]["model_version"],
            "received_from": (today - timedelta(minutes=1)).isoformat(),
            "received_before": (today + timedelta(minutes=10)).isoformat(),
        }
        journal = expect(manager.get("/api/journal", params=params), 200).json()
        assert [row["frame_id"] for row in journal] == [line_frame_id]
        assert [row["frame_id"] for row in expect(engineer.get("/api/journal", params=params), 200).json()] == [line_frame_id]
        assert expect(manager.get("/api/journal", params={**params, "line_id": "line-2"}), 200).json() == []

        classes = {mask["class_id"] for mask in line_frame["inspection"]["masks"] if mask["area_pixels"] > 0}
        assert classes, "Use at least one prepared sample with a detected defect"
        filtered = {**params, "class_id": min(classes)}
        assert [row["frame_id"] for row in expect(manager.get("/api/journal", params=filtered), 200).json()] == [line_frame_id]
        report = expect(manager.get("/api/analytics", params=filtered), 200).json()
        assert [(line["line_id"], line["received"], line["segmented"]) for line in report["lines"]] == [("line-1", 1, 1)]
        assert {row["class_id"] for row in report["classes"] if row["count"] == 1} == classes

        expect(admin.put(access_url, json={"role": "operator", "line_ids": []}), 200)
        assert expect(operator.get("/api/me"), 200).json()["can_force_segmentation"] is False
        expect(operator.get(line_url), 404, "frame_not_found")
        expect(operator.get(url), 200)

        second_session = make_client()
        login(second_session, **credentials, role="operator")
        expect(admin.delete(account_url), 204)
        expect(admin.delete(account_url), 204)
        expect(operator.get("/api/me"), 401, "authentication_required")
        expect(second_session.get("/api/me"), 401, "authentication_required")
        expect(operator.post("/api/session", json=credentials), 401, "invalid_credentials")
        expect(admin.put(access_url, json={"role": "operator"}), 404, "user_not_found")
        directory = expect(admin.get("/api/admin/users"), 200).json()
        assert all(user["id"] != account["id"] for user in directory["users"])
        assert expect(manager.get(line_url), 200).json()["inspection"] == line_frame["inspection"]
        events = expect(admin.get("/api/admin/audit", params={"limit": 100}), 200).json()
        removals = [event for event in events if event["action"] == "user_deleted" and event["subject"] == account["id"]]
        assert len(removals) == 1 and removals[0]["actor_id"] == admin_account["id"]

    print("Roles, account deletion, journal, analytics and forced segmentation smoke test passed")


if __name__ == "__main__":
    main()
