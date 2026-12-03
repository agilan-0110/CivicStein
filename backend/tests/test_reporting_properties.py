"""Property-based tests for Specs 03 and 04."""

from __future__ import annotations

import asyncio
import re
import uuid

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st
from pydantic import ValidationError

from app.core.exceptions import NotFoundError
from app.intelligence.schemas import ClassificationResult
from app.modules.auth.tokens import bind_credential_to_resource, generate_guest_credential, hash_guest_credential
from app.modules.complaints.media import EvidenceRejectedError, validate_photo
from app.modules.complaints.service import get_authorized, new_reference

pytestmark = pytest.mark.usefixtures("patched_env")
FAST = settings(max_examples=60, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


async def _db():
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from sqlalchemy.pool import StaticPool

    from app.core.database import Base
    from app.modules import registry  # noqa: F401

    engine = create_async_engine("sqlite+aiosqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    return engine, async_sessionmaker(engine, expire_on_commit=False)


# Spec 03 Property 1: guest credential isolation
@settings(max_examples=25, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.text(min_size=1, max_size=80))
def test_property_guest_credential_isolation(guess):
    from app.modules.complaints.models import Complaint

    async def scenario():
        engine, factory = await _db()
        try:
            creds = [generate_guest_credential(), generate_guest_credential()]
            async with factory() as db:
                for i, cred in enumerate(creds):
                    cid = uuid.uuid4()
                    db.add(Complaint(id=cid, reference=f"CS-2026-AAAAAAA{i + 2}", submission_type="guest",
                                     tracking_binding=bind_credential_to_resource(hash_guest_credential(cred), cid)))
                await db.commit()
                assert (await get_authorized(db, "CS-2026-AAAAAAA2", citizen=None, guest_credential=creds[0])).reference
                for reference, wrong in (("CS-2026-AAAAAAA2", creds[1]), ("CS-2026-AAAAAAA3", creds[0]), ("CS-2026-AAAAAAA2", guess)):
                    if wrong == creds[0] and reference == "CS-2026-AAAAAAA2":
                        continue
                    with pytest.raises(NotFoundError):
                        await get_authorized(db, reference, citizen=None, guest_credential=wrong)
        finally:
            await engine.dispose()

    asyncio.run(scenario())


# Spec 03 Property 2: content-based upload validation
@FAST
@given(st.binary(max_size=4096), st.sampled_from([b"", b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n", b"RIFF\x00\x00\x00\x00WEBP"]))
def test_property_random_bytes_are_never_accepted_as_photos(body, prefix):
    with pytest.raises(EvidenceRejectedError):
        validate_photo(prefix + body)


# Spec 03 Property 3: reference format and uniqueness
@FAST
@given(st.integers(min_value=2, max_value=200))
def test_property_reference_format_and_uniqueness(count):
    refs = [new_reference() for _ in range(count)]
    assert all(re.fullmatch(r"CS-\d{4}-[A-HJ-NP-Z2-9]{8}", r) for r in refs)
    assert len(set(refs)) == len(refs)


# Spec 04 Property 3: output validation
@FAST
@given(st.fixed_dictionaries({
    "candidates": st.lists(st.fixed_dictionaries({
        "domain": st.sampled_from(["roads", "water_supply", "drainage", "streetlights", "electricity", "sewers", ""]),
        "confidence": st.one_of(st.floats(allow_nan=True), st.integers(-5, 5), st.text(max_size=3)),
    }), max_size=7),
    "uncertain": st.one_of(st.booleans(), st.text(max_size=5), st.none()),
}))
def test_property_classification_output_is_validated(raw):
    try:
        result = ClassificationResult.model_validate(raw)
    except ValidationError:
        return
    allowed = {"roads", "water_supply", "drainage", "streetlights", "electricity"}
    assert all(c.domain in allowed and 0 <= c.confidence <= 1 for c in result.candidates)
    assert len(result.candidates) <= 5


# Spec 04 Property 1: single claim under concurrency
@settings(max_examples=10, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(st.integers(min_value=2, max_value=6))
def test_property_single_claim(claimants):
    from app.modules.complaints.models import Complaint
    from app.workers.jobs import claim_next, new_pipeline_job

    async def scenario():
        engine, factory = await _db()
        try:
            async with factory() as db:
                cid = uuid.uuid4()
                db.add(Complaint(id=cid, reference="CS-2026-BBBBBBBB", submission_type="citizen"))
                db.add(new_pipeline_job(cid))
                await db.commit()

            async def attempt():
                async with factory() as db:
                    return await claim_next(db)

            results = await asyncio.gather(*(attempt() for _ in range(claimants)))
            assert sum(r is not None for r in results) == 1
        finally:
            await engine.dispose()

    asyncio.run(scenario())
