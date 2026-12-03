# Design Document

## Overview

A new `complaints` module adds the Reporting_API. Submission validates media in memory, uploads objects to the private Supabase bucket under random names, then writes Complaint, Evidence, Status_History and a Processing_Job in one transaction. If the transaction fails, uploaded objects are deleted. The response is 202 with the Reference. AI work (Spec 04) is picked up later by an in-process worker.

## Architecture

```mermaid
flowchart LR
    PWA[Citizen PWA] -- multipart --> API[POST /api/v1/complaints]
    API --> V[media validation + SHA-256 + dHash]
    V --> S[(Supabase Storage private bucket)]
    V --> DB[(complaints, evidence, status_history, processing_jobs)]
    DB --> W[in-process worker - Spec 04]
```

## Components and Interfaces

- `modules/complaints/media.py`: `validate_photo(bytes) -> PhotoInfo`, `validate_audio(bytes) -> AudioInfo`, `dhash(image) -> str`, `hamming(a, b) -> int`. Content sniffing by magic bytes plus a full Pillow decode for photos.
- `modules/complaints/storage.py`: `EvidenceStore` protocol (`upload`, `download`, `delete`, `signed_url`) with `SupabaseEvidenceStore` (sync SDK called through `asyncio.to_thread`, bucket created private on first use) and `MemoryEvidenceStore` for tests. FastAPI dependency `get_evidence_store`.
- `modules/complaints/service.py`: `submit`, `get_for_citizen`, `get_for_guest`, `list_for_citizen`, `signed_evidence_url`.
- `modules/complaints/router.py`: endpoints listed below. Guest credentials are parsed from `Authorization: Guest <credential>`.
- Guest credential: `generate_guest_credential()` and `bind_credential_to_resource(hash, complaint_id)` from Spec 02.
- Reference: `CS-<year>-<8 chars>` from an unambiguous 31-character alphabet, unique constraint, regenerated on collision.

| Method | Path | Auth | Result |
|---|---|---|---|
| POST | `/api/v1/complaints` | citizen bearer or none | 202 reference, status, tracking_credential (guest) |
| GET | `/api/v1/complaints/mine` | citizen | paginated list |
| GET | `/api/v1/complaints/{reference}` | owner citizen or `Guest` credential | details, history, evidence, preliminary AI |
| GET | `/api/v1/complaints/{reference}/evidence/{evidence_id}/url` | same | signed URL, 300 s |

## Data Models

- `complaints`: id, reference (unique), citizen_id (nullable FK), submission_type (`citizen`/`guest`), tracking_binding (nullable digest), claimed_at, description, description_language (`en`/`ta`/`auto`), status, latitude, longitude, gps_accuracy_m, location_source (`device`/`manual`/`none`), device_latitude, device_longitude, landmark, captured_at, received_at, safety_exception_reason, ai_consent, ai_status, preliminary_categories (JSON), verification_flags (JSON), created_at, updated_at.
- `evidence`: id, complaint_id (FK, cascade), kind (`photo`/`audio`), storage_path (unique), content_type, size_bytes, sha256, perceptual_hash, width, height, duplicate_of_evidence_id, captured_at, created_at.
- `complaint_status_history`: id, complaint_id, from_status, to_status, actor_type, actor_user_id, note, created_at.
- `processing_jobs` and `ai_analyses`: defined in Spec 04, created by the same migration `0004`.

## Correctness Properties

### Property 1: Guest credential isolation

For any two complaints and any credential issued for one of them, access to the other complaint is always denied, and access to the issuing complaint is granted only with the exact credential.

**Validates: Requirements 2.2, 2.4, 3.2**

### Property 2: Content-based upload validation

For any byte string that is not a decodable supported image, photo validation always fails, regardless of the declared MIME type or file name.

**Validates: Requirements 4.2, 4.3**

### Property 3: Reference format and uniqueness

For any batch of generated references, every value matches `CS-YYYY-[A-Z2-9]{8}` and no two are equal.

**Validates: Requirements 1.7**

## Error Handling

`EVIDENCE_INVALID` (422, rule codes such as `unsupported_type`, `too_large`, `too_many_pixels`, `corrupt_image`), `REPORT_INVALID` (422, for example `description_or_audio_required`, `safety_reason_required`), `STORAGE_UNAVAILABLE` (503), `TOO_MANY_REQUESTS` (429), `NOT_FOUND` (404) for every unauthorized complaint access.

## Testing Strategy

Isolated pytest suite on in-memory SQLite with `MemoryEvidenceStore`: authorization and IDOR, guest credential isolation (Hypothesis), upload validation (Hypothesis over random bytes), duplicate flagging, upload cleanup on failure. Live: non-destructive `alembic upgrade head` on Supabase and a bucket round trip with a synthetic image. Playwright: guest and citizen reporting with fake camera and microphone devices and a fixed geolocation.