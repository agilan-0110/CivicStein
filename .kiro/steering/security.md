---
inclusion: always
---
# Security, privacy and evidence

## Authentication and authorization
Public map and guest reporting require no account. Registered citizens use email/password, Argon2 and short-lived JWT. Public signup creates citizens only. Officials, supervisors and admins are provisioned by authorized admins; enforce role AND resource/department scope server-side. Rotate/revoke refresh tokens if implemented; persist hashed sessions. Guest tracking uses cryptographically random >=256-bit tokens, hash at rest, send in authorization header, never log or expose in public URLs; ticket ID alone grants no access. Claiming requires authenticated citizen plus valid token; atomically revoke guest access on claim. Explain lost-token recovery limitations. Rate-limit guest submission and token attempts; verify Turnstile server-side if enabled.

## Evidence
Use in-app camera and device geolocation with consent; record capture time, GPS accuracy and server receipt time separately. Do not claim browser capture proves authenticity. Provide safe exception flow. Validate coordinates, MIME by content, file size, dimensions and allowed media; use random storage paths. Compute SHA256 and image perceptual hash; flag duplicates and inconsistent voice/image evidence. Keep originals in private buckets; issue short-lived signed URLs after authorization. Do not expose original citizen photos/audio or precise sensitive locations publicly. Public evidence must be sanitized and approved.

## Workflow safety
Human approval for complex correlation and cross-department plans. Authorized verification before task completion and incident closure. Mandatory tasks must be complete; reject cyclic dependencies; immediate safety tasks must not be blocked by unrelated work. Record approvals, overrides, evidence reviews and status transitions in audit logs. AI output is untrusted and schema validated; never execute model-generated commands or allow it to grant permissions.

## Infrastructure
Keep secrets server-side; .env ignored, .env.example placeholders. HTTPS, restricted CORS, least-privilege database credentials, RLS for exposed tables, parameterized queries, bounded uploads and rate limits. Never expose Supabase service key. Do not log tokens, passwords, raw audio or sensitive location data. Use synthetic/consented redacted demo evidence, especially with free AI providers. Test ownership, IDOR, role escalation, token replay, invalid uploads and public data leakage. Define retention and deletion policy before real deployment; this MVP is not production-certified.
