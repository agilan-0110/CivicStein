---
inclusion: always
---
# CivicStein — Product

Tagline: Connecting failures. Reviving cities.
Kiroween category: Frankenstein.

## Vision
Connect citizen observations, investigate potential infrastructure root causes, anticipate cascading risks and coordinate evidence-based departmental resolution. Citizens and department officials are equally important primary users. This is a simulated municipal workflow, not an official emergency or government service.

## Scope
Roads, water supply, drainage, streetlights and electricity. Mobile-first citizen PWA, desktop-first department portal, public infrastructure map. English and Tamil reporting.

## Requirements
- Guests and registered citizens can report without choosing a department. Capture live in-app photo, GPS, accuracy, timestamp and voice; offer text and safe evidence exceptions when capture is unsafe or inaccessible. Never encourage approaching hazards.
- Return individual complaint ticket immediately after durable submission; process AI asynchronously. Guest tracking uses a private high-entropy token; registered citizens have history and notifications. Allow secure guest complaint claiming.
- Check duplicate images, location plausibility and voice-image consistency; flag uncertainty rather than reject legitimate complaints. Capture metadata does not prove authenticity.
- Correlate spatially, temporally, semantically and by infrastructure dependencies. Preserve individual complaints under master incidents; create department tasks with dependencies.
- Routine high-confidence routing may be automatic; complex cross-category grouping and repair plans require authorized human approval. AI hypotheses are not confirmed causes.
- Retrieve engineering sources and curated graph paths to explain possible causes, future risks, alternative explanations and recommended inspections.
- Prioritize safety, severity, future risk, affected population, critical infrastructure, recurrence and waiting time. Configurable SLA deadlines and escalation; critical hazards override scoring.
- Department officials acknowledge, investigate, repair and submit live GPS evidence. Require after-repair evidence and additional before/during evidence where applicable. Authorized verification and completion of mandatory tasks precede closure.
- Citizens can track, provide feedback, request reopening and add evidence to their own reports. Registered citizens can mark themselves affected once per incident.
- Public map shows sanitized incident details, progress and approved risk alerts; private evidence and unverified hypotheses remain restricted.

## MVP priorities
P0: hybrid auth, reporting, evidence checks, incident correlation, RAG + graph reasoning, risk analysis, task approval and repair evidence, public map.
P1: SLA, community participation, feedback, notifications, analytics and AI before/after comparison.
P2: offline drafts, push, heatmaps, graph explorer and exports.
Out of scope: live government integration, IoT, trained predictive models, deepfake detection, native apps.

## Demo
Use clearly labeled synthetic complaints involving leakage, road damage and streetlight failure. Show citizen submission, correlation proposal, grounded investigation, human approval, coordinated tasks, repair verification and public progress. Never present simulated repairs as real.
