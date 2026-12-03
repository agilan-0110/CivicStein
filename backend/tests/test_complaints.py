"""Reporting API: submission, guest credentials, authorization, uploads, duplicates, cleanup."""

from __future__ import annotations

import re
from unittest.mock import patch

from sqlalchemy import func, select

from app.modules.complaints.models import Complaint, ComplaintStatusHistory, Evidence
from app.workers.models import ProcessingJob
from tests.auth_helpers import ROADS_ID, bearer, create_user, login
from tests.report_helpers import noise_jpeg, resized, store, submit, wav_bytes  # noqa: F401

REF = re.compile(r"^CS-\d{4}-[A-Z2-9]{8}$")


def guest(credential):
    return {"Authorization": f"Guest {credential}"}


async def _count(factory, model):
    async with factory() as s:
        return await s.scalar(select(func.count()).select_from(model))


async def test_guest_submission_returns_reference_and_one_time_credential(client, auth_db, store):
    response = await submit(client)
    assert response.status_code == 202, response.text
    body = response.json()
    assert REF.match(body["reference"]) and body["status"] == "submitted" and body["ai_processing"] == "queued"
    credential = body["tracking_credential"]
    assert len(credential) >= 43
    async with auth_db() as s:
        complaint = await s.scalar(select(Complaint))
        assert complaint.submission_type == "guest" and complaint.citizen_id is None
        assert complaint.tracking_binding and credential not in complaint.tracking_binding
        evidence = await s.scalar(select(Evidence))
        assert evidence.sha256 and evidence.perceptual_hash and "capture.jpg" not in evidence.storage_path
        assert (await s.scalar(select(ProcessingJob))).status == "queued"
        assert (await s.scalar(select(ComplaintStatusHistory))).to_status == "submitted"
    assert list(store.objects) == [evidence.storage_path]


async def test_guest_tracking_requires_matching_credential(client, auth_db, store):
    first = (await submit(client)).json()
    second = (await submit(client)).json()
    ok = await client.get(f"/api/v1/complaints/{first['reference'].lower()}", headers=guest(first["tracking_credential"]))
    assert ok.status_code == 200 and ok.json()["reference"] == first["reference"]
    assert "tracking_binding" not in ok.text and first["tracking_credential"] not in ok.text
    for headers in ({}, guest("wrong-credential"), guest(second["tracking_credential"]),
                    {"Authorization": f"Bearer {first['tracking_credential']}"}):
        response = await client.get(f"/api/v1/complaints/{first['reference']}", headers=headers)
        assert response.status_code in (401, 404)
    assert (await client.get("/api/v1/complaints/CS-2026-ZZZZZZZZ", headers=guest(first["tracking_credential"]))).status_code == 404


async def test_citizen_submission_history_and_isolation(client, auth_db, store):
    await create_user(auth_db, email="asha@example.com")
    await create_user(auth_db, email="ravi@example.com")
    asha = bearer(await login(client, "asha@example.com"))
    ravi = bearer(await login(client, "ravi@example.com"))
    body = (await submit(client, headers=asha)).json()
    assert body["tracking_credential"] is None
    mine = (await client.get("/api/v1/complaints/mine", headers=asha)).json()
    assert mine["total"] == 1 and mine["items"][0]["reference"] == body["reference"]
    assert (await client.get("/api/v1/complaints/mine", headers=ravi)).json()["total"] == 0
    assert (await client.get(f"/api/v1/complaints/{body['reference']}", headers=asha)).status_code == 200
    assert (await client.get(f"/api/v1/complaints/{body['reference']}", headers=ravi)).status_code == 404
    assert (await client.get("/api/v1/complaints/mine")).status_code == 401


async def test_staff_cannot_submit_or_read(client, auth_db, store):
    await create_user(auth_db, email="off@example.org", role="official", department_id=ROADS_ID)
    staff = bearer(await login(client, "off@example.org"))
    assert (await submit(client, headers=staff)).status_code == 403
    body = (await submit(client)).json()
    assert (await client.get(f"/api/v1/complaints/{body['reference']}", headers=staff)).status_code == 404


async def test_report_rules(client, auth_db, store):
    none = await submit(client, description="", photo=None, safety_reason="unsafe")
    assert none.status_code == 422 and none.json()["error"]["detail"]["rule"] == "description_or_audio_required"
    no_photo = await submit(client, photo=None)
    assert no_photo.status_code == 422 and no_photo.json()["error"]["detail"]["rule"] == "safety_reason_required"
    no_gps = await submit(client, latitude="__omit__", longitude="__omit__")
    assert no_gps.json()["error"]["detail"]["rule"] == "safety_reason_required"
    bad = await submit(client, latitude="91")
    assert bad.status_code == 422
    excepted = await submit(client, photo=None, safety_reason="Live wires on the ground, not safe to approach.")
    assert excepted.status_code == 202
    voice_only = await submit(client, description="", audio=wav_bytes(), photo=None, safety_reason="Night, unsafe.")
    assert voice_only.status_code == 202
    async with auth_db() as s:
        flags = (await s.scalar(select(Complaint).where(Complaint.reference == excepted.json()["reference"]))).verification_flags
        assert flags["no_photo"] is True


async def test_manual_location_keeps_device_position(client, auth_db, store):
    body = (await submit(client, location_source="manual", latitude="13.05", longitude="80.25",
                         device_latitude="13.0827", device_longitude="80.2707", landmark="Near Gate 2")).json()
    async with auth_db() as s:
        c = await s.scalar(select(Complaint).where(Complaint.reference == body["reference"]))
        assert (c.location_source, c.latitude, c.device_latitude, c.landmark) == ("manual", 13.05, 13.0827, "Near Gate 2")
        assert c.verification_flags["citizen_selected_location"] is True


async def test_upload_validation_uses_file_content(client, auth_db, store):
    jpeg = noise_jpeg(7)
    cases = {
        "unsupported_type": b"<html>not an image</html>" * 10,
        "corrupt_image": jpeg[: len(jpeg) // 2],
        "too_large": b"\xff\xd8\xff" + b"0" * (8 * 1024 * 1024),
    }
    for rule, data in cases.items():
        response = await submit(client, photo=data)
        assert response.status_code == 422, rule
        assert response.json()["error"]["detail"] == {"kind": "photo", "rule": rule}
    audio = await submit(client, audio=b"MZ" + b"\x00" * 200)
    assert audio.json()["error"]["detail"] == {"kind": "audio", "rule": "unsupported_type"}
    assert store.objects == {} and await _count(auth_db, Complaint) == 0


async def test_duplicate_photos_are_flagged_not_rejected(client, auth_db, store):
    photo = noise_jpeg(11, (96, 72))
    first = await submit(client, photo=photo)
    exact = await submit(client, photo=photo)
    near = await submit(client, photo=resized(photo, (80, 60)))
    assert {first.status_code, exact.status_code, near.status_code} == {202}
    async with auth_db() as s:
        flags = {c.reference: c.verification_flags for c in await s.scalars(select(Complaint))}
    assert "possible_duplicate_photo" not in flags[first.json()["reference"]]
    assert flags[exact.json()["reference"]]["possible_duplicate_photo"] == "exact"
    assert flags[near.json()["reference"]]["possible_duplicate_photo"] == "near"


async def test_partial_upload_failure_cleans_up(client, auth_db, store):
    store.fail_uploads_after = 1  # photo uploads, audio fails
    response = await submit(client, audio=wav_bytes())
    assert response.status_code == 503 and response.json()["error"]["code"] == "STORAGE_UNAVAILABLE"
    assert store.objects == {} and await _count(auth_db, Complaint) == 0


async def test_database_failure_cleans_up_uploaded_objects(client, auth_db, store):
    with patch("app.modules.complaints.service.new_pipeline_job", side_effect=RuntimeError("db down")):
        response = await submit(client)
    assert response.status_code == 503
    assert store.objects == {} and await _count(auth_db, Complaint) == 0


async def test_signed_url_requires_authorization(client, auth_db, store):
    first = (await submit(client)).json()
    second = (await submit(client)).json()
    detail = (await client.get(f"/api/v1/complaints/{first['reference']}", headers=guest(first["tracking_credential"]))).json()
    evidence_id = detail["evidence"][0]["id"]
    url = f"/api/v1/complaints/{first['reference']}/evidence/{evidence_id}/url"
    ok = await client.get(url, headers=guest(first["tracking_credential"]))
    assert ok.status_code == 200 and ok.json()["expires_in"] <= 300
    assert (await client.get(url)).status_code == 404
    assert (await client.get(url, headers=guest(second["tracking_credential"]))).status_code == 404
    other = f"/api/v1/complaints/{second['reference']}/evidence/{evidence_id}/url"
    assert (await client.get(other, headers=guest(second["tracking_credential"]))).status_code == 404


async def test_guest_submissions_are_rate_limited(client, auth_db, store):
    for _ in range(10):
        assert (await submit(client, photo=None, safety_reason="unsafe")).status_code == 202
    response = await submit(client, photo=None, safety_reason="unsafe")
    assert response.status_code == 429 and int(response.headers["retry-after"]) >= 1


async def test_credentials_and_media_never_logged(client, auth_db, store, capsys):
    body = (await submit(client)).json()
    await client.get(f"/api/v1/complaints/{body['reference']}", headers=guest(body["tracking_credential"]))
    logged = capsys.readouterr()
    assert body["tracking_credential"] not in logged.out + logged.err
    assert "13.0827" not in logged.out + logged.err
