"""Exercise a running MVP stack with both configured demo accounts."""

import os
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from time import monotonic, sleep
from uuid import uuid4

import httpx
from PIL import Image


def wait_for(fetch, ready, timeout=25):
    deadline = monotonic() + timeout
    while monotonic() < deadline:
        value = fetch()
        if ready(value):
            return value
        sleep(0.15)
    raise AssertionError(f"Timed out waiting for {fetch}: {value}")


def expect(response, status, code=None):
    assert response.status_code == status, (response.request.url, response.status_code, response.text[:300])
    if code:
        assert response.json()["detail"]["code"] == code, response.text
    return response


def start(client, line_id, seconds, key):
    return client.post(f"/api/lines/{line_id}/runs", json={"duration_seconds": seconds},
                       headers={"Idempotency-Key": key})


def submit(client, key, content, filename="sample.jpg"):
    return client.post("/api/uploads", files={"file": (filename, content)},
                       headers={"Idempotency-Key": key})


def check_masks(client, frame, denied_client=None):
    inspection = frame["inspection"]
    layers = inspection["masks"]
    assert inspection["segmentation_error_code"] is None
    assert inspection["classified_at"]
    if inspection["probability"] < inspection["threshold"]:
        assert inspection["segmentation_status"] == "skipped_below_threshold"
        assert not layers
        url = f"/api/frames/{frame['frame_id']}/masks/1"
        expect(client.get(url), 404, "mask_not_found")
        return []

    assert inspection["segmentation_status"] == "completed"
    assert inspection["segmentation_model_version"].startswith("baseline_unet_segmentator:")
    assert [layer["class_id"] for layer in layers] == [1, 2, 3, 4]
    contents = []
    for layer in layers:
        response = expect(client.get(layer["url"]), 200)
        assert response.headers["content-type"] == "image/png"
        assert response.headers["cache-control"] == "private, no-store"
        with Image.open(BytesIO(response.content)) as mask:
            assert mask.mode == "L"
            assert mask.size == (layer["width"], layer["height"])
            histogram = mask.histogram()
            assert histogram[0] + histogram[255] == mask.width * mask.height
            assert layer["area_pixels"] == histogram[255]
            assert layer["area_fraction"] == histogram[255] / (mask.width * mask.height)
        if denied_client is not None:
            expect(denied_client.get(layer["url"]), 404, "frame_not_found")
        contents.append(response.content)
    return contents


def jpeg_at_size(original, target):
    remainder = target - len(original)
    comments = bytearray()
    while remainder:
        segment = min(remainder, 65537)
        if 0 < remainder - segment < 4:
            segment -= 4
        comments.extend(b"\xff\xfe" + (segment - 2).to_bytes(2, "big") + b"." * (segment - 4))
        remainder -= segment
    return original[:2] + comments + original[2:]


def main():
    base_url = os.getenv("API_URL", "http://localhost:8000")
    with (
        httpx.Client(base_url=base_url, timeout=15) as first,
        httpx.Client(base_url=base_url, timeout=15) as second,
    ):
        expect(first.get("/api/lines"), 401, "authentication_required")
        expect(first.get("/api/lines/line-1/queue"), 401, "authentication_required")
        assert "SwaggerUIBundle" in expect(first.get("/docs"), 200).text
        schema = expect(first.get("/openapi.json"), 200).json()
        assert schema["paths"]["/api/session"]["post"]["tags"] == ["Аутентификация"]
        mask_response = schema["paths"]["/api/frames/{frame_id}/masks/{class_id}"]["get"]["responses"]["200"]
        assert "image/png" in mask_response["content"]
        expect(first.get("/api/me"), 401, "authentication_required")
        expect(first.post("/api/register", json={"username": "new", "password": "sample"}), 404)
        expect(first.post("/api/session", json={"username": "unknown", "password": "incorrect"}),
               401, "invalid_credentials")
        for client, name in ((first, "OPERATOR_ONE"), (second, "OPERATOR_TWO")):
            username = os.environ[f"{name}_USERNAME"]
            response = expect(client.post("/api/session", json={
                "username": username, "password": os.environ[f"{name}_PASSWORD"],
            }), 200)
            assert "httponly" in response.headers["set-cookie"].lower()
            assert expect(client.get("/api/me"), 200).json()["username"] == username
        assert [line["line_id"] for line in expect(first.get("/api/lines"), 200).json()] == ["line-1", "line-2"]
        assert [line["line_id"] for line in expect(second.get("/api/lines"), 200).json()] == ["line-1"]
        expect(second.get("/api/lines/line-2/queue"), 404, "line_not_found")
        expect(start(second, "line-2", 5, str(uuid4())), 404, "line_not_found")

        contenders = [(first, str(uuid4())), (second, str(uuid4()))]
        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(lambda pair: start(pair[0], "line-1", 60, pair[1]), contenders))
        assert sorted(response.status_code for response in results) == [202, 409]
        winner = next(i for i, result in enumerate(results) if result.status_code == 202)
        initiator, key = contenders[winner]
        observer, _ = contenders[1 - winner]
        run = results[winner].json()["run_id"]
        run_url = f"/api/runs/{run}"
        assert expect(start(initiator, "line-1", 60, key), 202).json()["run_id"] == run
        expect(start(initiator, "line-1", 59, key), 409, "idempotency_conflict")
        run_2 = expect(start(first, "line-2", 8, str(uuid4())), 202).json()["run_id"]
        run_2_url = f"/api/runs/{run_2}"
        expect(second.get(run_2_url), 404, "run_not_found")
        assert expect(observer.get(run_url), 200).json()["can_stop"] is False
        expect(observer.post(f"{run_url}/stop"), 403, "only_initiator_can_stop")
        expect(initiator.post(f"{run_url}/stop", headers={"Origin": "https://invalid.example"}),
               403, "origin_forbidden")

        both_running = wait_for(
            lambda: [expect(first.get(url), 200).json() for url in (run_url, run_2_url)],
            lambda items: all(item["status"] == "running" and item["counts"]["received"] for item in items),
        )
        assert all(item["status"] == "running" for item in both_running)
        expect(initiator.post(f"{run_url}/stop"), 202)
        stopped = wait_for(lambda: expect(first.get(run_url), 200).json(),
                           lambda current: current["status"] == "stopped")
        assert stopped["reason"] == "stop_requested"
        expect(initiator.post(f"{run_url}/stop"), 202)
        assert expect(first.get(run_2_url), 200).json()["status"] in {"running", "completed"}

        line_frames = wait_for(lambda: expect(first.get(f"{run_url}/frames"), 200).json(),
                               lambda rows: rows and rows[0]["inspection"]["status"] == "completed")
        line_frame = line_frames[0]
        queue = expect(observer.get("/api/lines/line-1/queue"), 200).json()
        assert all(frame["source"] == "line" and frame["inspection"]["status"] in {"queued", "processing"}
                   for frame in queue)
        assert line_frame["frame_id"] not in {frame["frame_id"] for frame in queue}
        frame_url = f"/api/frames/{line_frame['frame_id']}"
        source = expect(first.get(f"{frame_url}/image"), 200)
        expect(observer.get(frame_url), 200)

        callback = f"/internal/lines/line-1/runs/{run}"
        auth = {"Authorization": f"Bearer {os.environ['LINE_1_CALLBACK_TOKEN']}"}
        retry = expect(first.post(
            f"{callback}/frames", headers=auth, data={"sequence_no": str(line_frame["sequence_no"])},
            files={"file": ("sample.jpg", source.content)},
        ), 200)
        assert retry.json()["frame_id"] == line_frame["frame_id"]
        expect(first.post(
            f"{callback}/frames", headers=auth, data={"sequence_no": "999999"},
            files={"file": ("sample.jpg", source.content)},
        ), 409, "run_closed")
        expect(first.post(f"{callback}/events", json=stopped["end_event"]), 401, "invalid_service_credentials")
        wrong_token = os.getenv("LINE_2_CALLBACK_TOKEN")
        if wrong_token:
            expect(first.post(f"{callback}/events", headers={"Authorization": f"Bearer {wrong_token}"},
                              json=stopped["end_event"]), 401, "invalid_service_credentials")
        expect(first.post(f"{callback}/events", headers=auth, json=stopped["end_event"]), 200)
        assert expect(first.get(run_url), 200).json()["counts"]["received"] == stopped["counts"]["received"]

        upload_key = str(uuid4())
        upload = expect(submit(first, upload_key, source.content), 202).json()
        assert expect(submit(first, upload_key, source.content), 202).json() == upload
        private_url = f"/api/frames/{upload['frame_id']}"
        manual = wait_for(lambda: expect(first.get(private_url), 200).json(),
                          lambda frame: frame["inspection"]["status"] == "completed")
        assert abs(manual["inspection"]["probability"] - line_frame["inspection"]["probability"]) < 1e-7
        assert 0 <= manual["inspection"]["probability"] <= 1
        assert check_masks(first, manual, second) == check_masks(observer, line_frame)
        assert expect(first.get(f"{private_url}/image"), 200).content == source.content
        for suffix in ("", "/image"):
            expect(second.get(private_url + suffix), 404, "frame_not_found")
        assert all(frame["frame_id"] != upload["frame_id"] for frame in second.get("/api/uploads").json())

        with Image.open(BytesIO(source.content)) as image:
            png = BytesIO()
            image.save(png, format="PNG")
        expect(submit(first, upload_key, png.getvalue(), "sample.png"), 409, "frame_payload_conflict")
        expect(submit(first, str(uuid4()), b"not an image"), 422, "invalid_image")
        expect(submit(first, str(uuid4()), png.getvalue(), "sample.png"), 202)

        if source.content[:2] == b"\xff\xd8":
            limit = 25 * 1024 * 1024
            at_limit = jpeg_at_size(source.content, limit)
            expect(submit(first, str(uuid4()), at_limit), 202)
            expect(submit(first, str(uuid4()), at_limit + b"x"), 413, "file_too_large")

        ended = wait_for(lambda: expect(first.get(run_2_url), 200).json(),
                         lambda current: current["status"] == "completed")
        assert ended["reason"] == "duration_elapsed"
        line_2_frames = wait_for(
            lambda: expect(first.get(f"{run_2_url}/frames"), 200).json(),
            lambda rows: rows and all(row["inspection"]["status"] == "completed" for row in rows),
        )
        for frame in line_2_frames:
            check_masks(first, frame, second)
        assert ended["counts"]["received"] > 0
        expect(first.delete("/api/session"), 204)
        expect(first.get("/api/lines"), 401, "authentication_required")
    print("MVP smoke test passed")


if __name__ == "__main__":
    main()
