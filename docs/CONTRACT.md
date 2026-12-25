# kitchen-copilot — Interface Contract v1

> Status: **FROZEN — protocol v1.0 (Phase 1, 2026-12-24).** This file (`docs/CONTRACT.md`) is the canonical contract.
> Change it only through a contract change request (CCR, see `docs/ARCHITECTURE.md` → "Parallel work").
> Approved defaults reflected here: `camera.mode = "browser"` (primary), timers run through occlusion (§5), no auto early flip (`allow_early_flip = false`), global `POST /api/session/undo`, `audio.locale = "pt-BR"` default (`en-US` until the server-speech change) with `en-US` as the fallback locale.
> Additive changes since the freeze (protocol stays 1.0): `InferenceStatus.error` (vision CCR 002); `pt-BR` prompts; `skip_step` semantics on the last step written down; server speech, `POST /api/tts` and `GET /api/tts/status` (endpoints 22 and 23, error `tts_unavailable`).
> Source of truth in code: `backend/shared/schemas.py` (wire models) and `backend/shared/types.py` + `protocols.py` (internal Python interfaces). They match **§7 Type reference**.
> Generated artifacts: `contract/schema/contract.schema.json`, `frontend/src/contract/types.gen.ts`.

---

## 0. Conventions

| Topic | Rule |
|---|---|
| Encoding | UTF-8 JSON, `snake_case` keys everywhere (TS types keep snake_case; no camelCase mapping). |
| **Geometry = normalized only** | Every coordinate in a geometry field (`BBox`, polygon points, occluders, ignore regions) is a float in **`[0.0, 1.0]`**, origin **top-left**, relative to the **oriented source frame** (after rotation/mirroring applied at capture). **No pixel coordinate ever appears in a geometry field.** `frame.width/height` and `CameraInfo` resolutions are informational only, so a resolution change never invalidates boxes or zones. |
| Geometry validation | pydantic enforces `0 ≤ x, y ≤ 1`, `0 < w, h ≤ 1`, `x + w ≤ 1 + 1e-6`, `y + h ≤ 1 + 1e-6`. The server clamps detections into range before serializing. Invalid client geometry → 422. |
| Boxes | `BBox = {"x","y","w","h"}`: top-left + size, normalized. The same format internally (Python) and on the wire. |
| Polygons | `{"type": "polygon", "points": [[x, y], ...]}`, 3–32 points, normalized, either winding, no self-intersection, area ≥ 0.001. |
| Time | `*_at` = server **wall-clock epoch ms** (int). `*_ms` = duration ms (int). `*_s` = seconds (int) in settings. The server uses a monotonic clock internally and converts at serialization. |
| IDs | Steak `"steak-<n>"` (n = 1-based display number, never reused in a session). Zone IDs from the recipe (`^[a-z][a-z0-9_-]{0,31}$`). Event/audio IDs are ULIDs. |
| Versioning | Every WS envelope has `"v": 1`. A breaking change bumps it. Additive fields are non-breaking: **clients ignore unknown fields**. |
| Nullability | Fields are always present. "No value" = `null` (never omitted). |

---

## 1. WebSocket `GET /ws` (server → client push)

### 1.1 Envelope
```json
{ "v": 1, "type": "state", "seq": 1842, "ts": 1766595900123, "payload": {} }
```
`seq` increases strictly per connection (a gap ⇒ the client calls `GET /api/session` to resync). `ts` = server wall time at send. The client clock offset = `min(client_now − ts)` over the last 30 messages.

### 1.2 Client → server (keep-alive only)
```json
{ "v": 1, "type": "ping", "ts": 1766595900000 }
```
Reply: `{ "v": 1, "type": "pong", "seq": 1843, "ts": 1766595900004, "payload": { "client_ts": 1766595900000 } }`. All mutations go through REST (§2). Any other client message → `error` with `code: "unsupported_message"`.

### 1.3 Message types

| `type` | When | Payload type (§7) |
|---|---|---|
| `hello` | Once, first message after connect | `Hello` |
| `state` | Right after `hello`, then on every core change (throttled ≤ 5 Hz) + 1 Hz heartbeat | `SessionState` (full snapshot) |
| `audio` | Something to speak | `AudioEvent` |
| `event` | Domain event (activity log / debug) | `DomainEvent` |
| `status` | 1 Hz | `SystemStatus` |
| `error` | Non-fatal server problem | `ErrorPayload` |
| `pong` | Reply to ping | `Pong` |

Full snapshots, not deltas (≤ 10 steaks → < 8 KB).

### 1.4 `hello`
```json
{
  "protocol_version": "1.0",
  "server_version": "0.1.0",
  "session_id": "01JH0Z3K6R5Q4N8V2W7X9Y1ABC",
  "capabilities": {
    "camera_modes": ["browser", "device", "url", "file", "test"],
    "vision": "real",
    "detector": "yolov8s-worldv2",
    "tts_engines": ["browser"]
  },
  "locale": "en-US"
}
```
`capabilities.tts_engines` also contains `"server"` when the server can synthesize speech (§2.3 #22).

### 1.5 `state` — `SessionState`
```json
{
  "session": { "id": "01JH0Z3K6R5Q4N8V2W7X9Y1ABC", "status": "running", "recipe_id": "pan-seared-steak", "recipe_name": "Pan-seared steak", "started_at": 1766595800000, "paused_at": null },
  "frame": { "frame_id": 5531, "captured_at": 1766595900010, "width": 1280, "height": 720 },
  "zones": [
    { "id": "prep",  "label": "Prep / Raw",     "color": "#60A5FA", "cooking": false, "steak_count": 1 },
    { "id": "sear",  "label": "Sear / Griddle", "color": "#F97316", "cooking": true,  "steak_count": 1 },
    { "id": "baste", "label": "Baste / Pan",    "color": "#FACC15", "cooking": true,  "steak_count": 0 }
  ],
  "steaks": [
    {
      "id": "steak-1", "number": 1, "label": "Steak #1", "track_id": 17,
      "bbox": { "x": 0.41, "y": 0.22, "w": 0.12, "h": 0.09 },
      "confidence": 0.71, "presence": "occluded", "last_seen_at": 1766595899010,
      "zone_id": "sear", "phase": "cooking",
      "step": { "id": "sear_side_2", "label": "Sear side 2", "index": 2, "count": 4, "side": 2 },
      "timer": { "step_id": "sear_side_2", "duration_ms": 150000, "elapsed_ms": 42100, "remaining_ms": 107900, "overdue_ms": 0, "running": true, "as_of": 1766595900100 },
      "pending_action": null,
      "attention": null,
      "history": [ { "step_id": "sear_side_1", "started_at": 1766595700000, "ended_at": 1766595853000, "duration_ms": 153000, "ended_by": "auto_flip" } ]
    },
    {
      "id": "steak-2", "number": 2, "label": "Steak #2", "track_id": null,
      "bbox": { "x": 0.08, "y": 0.66, "w": 0.10, "h": 0.08 },
      "confidence": 0.64, "presence": "visible", "last_seen_at": 1766595900010,
      "zone_id": "prep", "phase": "waiting",
      "step": { "id": "wait", "label": "Waiting", "index": 0, "count": 4, "side": null },
      "timer": null, "pending_action": null, "attention": null, "history": []
    }
  ],
  "occluders": [ { "bbox": { "x": 0.45, "y": 0.18, "w": 0.15, "h": 0.20 }, "kind": "hand", "score": 0.58 } ],
  "next_action": { "steak_ids": ["steak-1"], "kind": "flip", "text": "Flip Steak #1 in 0:15", "urgency": "soon", "due_at": 1766596008000 },
  "checklist": [
    { "id": "global:zones", "steak_id": null, "step_id": null, "label": "Calibrate zones", "status": "done", "timer": null, "completed_at": 1766595000000 },
    { "id": "steak-1:sear_side_1", "steak_id": "steak-1", "step_id": "sear_side_1", "label": "Steak #1 · Sear side 1", "status": "done", "timer": null, "completed_at": 1766595853000 },
    { "id": "steak-1:sear_side_2", "steak_id": "steak-1", "step_id": "sear_side_2", "label": "Steak #1 · Sear side 2", "status": "active", "timer": { "step_id": "sear_side_2", "duration_ms": 150000, "elapsed_ms": 42100, "remaining_ms": 107900, "overdue_ms": 0, "running": true, "as_of": 1766595900100 }, "completed_at": null },
    { "id": "steak-1:baste", "steak_id": "steak-1", "step_id": "baste", "label": "Steak #1 · Butter baste", "status": "upcoming", "timer": null, "completed_at": null }
  ],
  "scene": { "degraded": false, "reasons": [], "camera_moved": false }
}
```
Rules:
- `frame` is `null` until the first processed frame. Zone **geometry** isn't repeated here (`GET /api/zones`).
- **Timer display rule:** `server_now = client_now − offset`. `elapsed = elapsed_ms + (running ? server_now − as_of : 0)`, `remaining = max(0, duration_ms − elapsed)`, `overdue = max(0, elapsed − duration_ms)`.
- `bbox` is the last known box, still sent while `occluded`/`lost` (the UI draws a ghost).
- `step.index` is 0-based within the recipe's `steps`. `count` = number of steps.

### 1.6 `audio` — `AudioEvent`
```json
{
  "id": "01JH0Z4M2C3D4E5F6G7H8J9KMN", "key": "flip_now",
  "params": { "steaks": "Steak #1 and #2" },
  "text": "Flip Steak #1 and #2 now.", "locale": "en-US",
  "priority": "urgent", "chime": true,
  "steak_ids": ["steak-1", "steak-2"],
  "dedupe_key": "flip_now:steak-1,steak-2:sear_side_1",
  "created_at": 1766595900000, "expires_at": 1766595915000
}
```
`priority`: `info < normal < urgent`. Urgent preempts current speech, normal queues, info is dropped if the queue is busy. Clients drop `expires_at < server_now` and dedupe by `id`. `text` is already rendered in `locale`.
**Locales:** `en-US` (always complete, the fallback) and `pt-BR` (added in Phase 3, the default setting). `locale` is a BCP-47 tag. When the requested locale lacks a key, the server falls back to `en-US` for that event and sets `locale: "en-US"` on it, so the client picks a matching voice. The steak name inside `text` is localized too ("Steak #1" / "Bife #1"). The `Steak.label` UI field stays English in v1. pt-BR example: `{ "key": "flip_now", "text": "Vire o Bife #1 e o #2 agora.", "locale": "pt-BR", ... }`.
Keys (v1): `session_started`, `zones_missing`, `steaks_seen`, `step_started`, `pre_alert`, `flip_now`, `flipped`, `move_now`, `moved`, `done`, `reminder`, `lost`, `found`, `unexpected_zone`, `camera_lost`, `camera_restored`, `scene_degraded`, `test`.

### 1.7 `event` — `DomainEvent`
```json
{ "id": "01JH0Z5A7B8C9D0E1F2G3H4J5K", "at": 1766595900000, "kind": "track_rebound", "steak_id": "steak-1", "data": { "old_track_id": 17, "new_track_id": 23, "reason": "reid_same_zone", "gap_ms": 6200 }, "text": "Steak #1 re-identified after 6.2 s" }
```
`kind`: `steak_created`, `zone_entered`, `zone_left`, `presence_changed`, `step_started`, `step_completed`, `action_due`, `flip_detected`, `steak_lost`, `steak_found`, `steak_removed`, `steak_dismissed`, `track_rebound`, `labels_swapped`, `undo`, `session_status`, `scene_degraded`, `scene_ok`. `data` is a free-form object (string/number/bool/null values), documented per kind in `schemas.py` docstrings.

### 1.8 `status` — `SystemStatus`
```json
{
  "camera": { "state": "live", "mode": "url", "source_label": "http://192.168.0.12:4747/video", "camera_key": null, "width": 1280, "height": 720, "fps": 29.8, "error": null },
  "inference": { "fps": 4.1, "latency_ms_p50": 180, "latency_ms_p95": 240, "model": "yolov8s-worldv2", "imgsz": 640, "device": "cpu", "error": null },
  "stream": { "fps": 29.5, "clients": 1 },
  "server": { "uptime_s": 913, "cpu_percent": 54.2 }
}
```
`source_label` never contains credentials (`rtsp://user:pass@host` → `rtsp://***@host`).
`camera.error` is about the video source only. `inference.error` is about the detector (failed download, unusable prompts, repeated inference errors, vision not installed). `inference.model: null` with no error = the detector is still loading.

### 1.9 `error` — `ErrorPayload` / `pong`
```json
{ "code": "camera_unavailable", "message": "Could not open http://192.168.0.12:4747/video", "recoverable": true }
```
```json
{ "client_ts": 1766595900000 }
```

---

## 2. REST API (prefix `/api`)

### 2.1 Error envelope & codes
Every non-2xx response:
```json
{ "error": { "code": "session_running", "message": "Stop the session before editing zones.", "details": {} } }
```

| HTTP | `code` |
|---|---|
| 404 | `not_found`, `recipe_not_found`, `steak_not_found` |
| 409 | `session_running`, `session_not_running`, `invalid_action`, `mode_mismatch`, `ingest_busy` |
| 422 | `validation_error` (`details.errors` = pydantic error list), `zones_invalid`, `source_invalid` |
| 503 | `camera_unavailable`, `no_frame`, `vision_unavailable`, `tts_unavailable` |
| 500 | `internal_error` |

### 2.2 Endpoint index

| # | Method & path | Request body | 2xx response |
|---|---|---|---|
| 1 | `GET /api/health` | – | `Health` |
| 2 | `GET /api/session` | – | `SessionState` |
| 3 | `POST /api/session/start` | `StartSessionRequest` | `SessionState` |
| 4 | `POST /api/session/pause` | – | `SessionState` |
| 5 | `POST /api/session/resume` | – | `SessionState` |
| 6 | `POST /api/session/stop` | – | `SessionState` |
| 7 | `POST /api/session/reset` | – | `SessionState` |
| 8 | `POST /api/session/undo` | – | `SessionState` (undoes the most recent transition of any steak) |
| 9 | `POST /api/session/steaks/{steak_id}/actions` | `SteakActionRequest` | `SessionState` |
| 10 | `GET /api/recipes` | – | `RecipeList` |
| 11 | `GET /api/recipes/{recipe_id}` | – | `Recipe` |
| 12 | `GET /api/zones?camera_key=<key>` | – | `ZoneConfig` (default: the active source's key) |
| 13 | `PUT /api/zones` | `ZoneConfig` | `ZoneConfig` |
| 14 | `GET /api/settings` | – | `Settings` |
| 15 | `PATCH /api/settings` | partial `Settings` (RFC 7386 merge patch) | `Settings` |
| 16 | `GET /api/cameras` | – | `CameraList` |
| 17 | `GET /api/camera` | – | `CameraState` |
| 18 | `PUT /api/camera` | `CameraSelection` | `CameraState` (202 semantics: opening is async, watch `status`) |
| 19 | `GET /api/frame.jpg` | – | `image/jpeg` (latest frame, for ROI calibration) |
| 20 | `GET /api/stream.mjpg` | – | `multipart/x-mixed-replace; boundary=frame` |
| 21 | `POST /api/audio/test` | `AudioTestRequest` | `204 No Content` |
| 22 | `POST /api/tts` | `TtsRequest` | `audio/wav` |
| 23 | `GET /api/tts/status` | – | `TtsStatus` |

Endpoint-specific errors: 3 → 409 `session_running`; 4/5/6/8/9 → 409 `session_not_running`; 9 → 404 `steak_not_found`, 409 `invalid_action`; 11 → 404 `recipe_not_found`; 13 → 409 `session_running`, 422 `zones_invalid`; 18 → 422 `source_invalid`, 503 `camera_unavailable`; 19 → 503 `no_frame`; 20 → 409 `mode_mismatch` (browser mode, whose video is local); 22 → 503 `tts_unavailable`, 422 `validation_error` (also a voice that doesn't speak `lang`).

### 2.3 Examples (request → response)

**1 `GET /api/health`**
```json
{ "status": "ok", "version": "0.1.0", "protocol_version": "1.0", "vision": "real" }
```
**3 `POST /api/session/start`**: request `{ "recipe_id": "pan-seared-steak" }` (`recipe_id` may be `null` → the settings' recipe). Response: `SessionState` (§1.5) with `session.status: "running"`.

**9 `POST /api/session/steaks/{steak_id}/actions`**: one of
```json
{ "action": "mark_flipped" }
{ "action": "mark_moved", "to_zone_id": "baste" }
{ "action": "adjust_time", "delta_ms": 15000 }
{ "action": "skip_step" }
{ "action": "restart_step" }
{ "action": "undo" }
{ "action": "dismiss" }
{ "action": "swap_with", "other_steak_id": "steak-2" }
```
Response: `SessionState`. Semantics: `skip_step` ends the current step and starts the next one. On the last step it finishes the steak (`phase: "done"`): when `pending_action.kind` is `remove` it confirms that the steak was taken off (`ended_by: "manual"`, checklist `done`), before that the step counts as `skipped`. `dismiss` removes the steak and adds a session ignore-region at its bbox. `undo` reverts that steak's last transition (one level). `adjust_time` changes the current step's duration (−duration < delta ≤ +600000).

**10 `GET /api/recipes`**
```json
{ "recipes": [ { "id": "pan-seared-steak", "version": 1, "name": "Pan-seared steak", "description": "Sear both sides on a griddle, then butter-baste in a finishing pan.", "zone_ids": ["prep", "sear", "baste"], "step_count": 4, "locales": ["en-US", "pt-BR"] } ] }
```
**11 `GET /api/recipes/pan-seared-steak`**
```json
{
  "id": "pan-seared-steak", "version": 1, "name": "Pan-seared steak",
  "description": "Sear both sides on a griddle, then butter-baste in a finishing pan.",
  "object": { "label": "Steak" },
  "zones": [
    { "id": "prep",  "label": "Prep / Raw",     "color": "#60A5FA", "cooking": false },
    { "id": "sear",  "label": "Sear / Griddle", "color": "#F97316", "cooking": true },
    { "id": "baste", "label": "Baste / Pan",    "color": "#FACC15", "cooking": true }
  ],
  "params": [
    { "id": "sear_per_side_s", "label": "Sear time per side", "unit": "s", "default": 150, "min": 30, "max": 600, "step": 15, "presets": [120, 150, 180] },
    { "id": "baste_s", "label": "Baste time", "unit": "s", "default": 60, "min": 15, "max": 300, "step": 15, "presets": [45, 60, 90] }
  ],
  "steps": [
    { "id": "wait",        "label": "Waiting",      "zone_id": "prep",  "kind": "hold",  "duration_param": null,              "side": null, "on_complete": null },
    { "id": "sear_side_1", "label": "Sear side 1",  "zone_id": "sear",  "kind": "timed", "duration_param": "sear_per_side_s", "side": 1,    "on_complete": { "action": "flip",   "to_zone_id": null } },
    { "id": "sear_side_2", "label": "Sear side 2",  "zone_id": "sear",  "kind": "timed", "duration_param": "sear_per_side_s", "side": 2,    "on_complete": { "action": "move",   "to_zone_id": "baste" } },
    { "id": "baste",       "label": "Butter baste", "zone_id": "baste", "kind": "timed", "duration_param": "baste_s",         "side": null, "on_complete": { "action": "remove", "to_zone_id": null } }
  ],
  "locales": ["en-US", "pt-BR"]
}
```
**12/13 `ZoneConfig`** (GET response = PUT body = PUT response)
```json
{
  "camera_key": "url-5e1c",
  "zones": [
    { "id": "prep",  "label": "Prep / Raw",     "color": "#60A5FA", "shape": { "type": "polygon", "points": [[0.02,0.55],[0.30,0.55],[0.30,0.95],[0.02,0.95]] } },
    { "id": "sear",  "label": "Sear / Griddle", "color": "#F97316", "shape": { "type": "polygon", "points": [[0.33,0.10],[0.66,0.10],[0.66,0.90],[0.33,0.90]] } },
    { "id": "baste", "label": "Baste / Pan",    "color": "#FACC15", "shape": { "type": "polygon", "points": [[0.70,0.20],[0.98,0.20],[0.98,0.80],[0.70,0.80]] } }
  ],
  "reference_frame_id": 5531,
  "updated_at": 1766595000000
}
```
Zone IDs must equal the active recipe's zone IDs (422 `zones_invalid`). A zone with no shape yet = `"shape": null`. Overlap is allowed; membership = the largest box-overlap ratio, ties → later recipe zone. `updated_at`/`reference_frame_id` are ignored on PUT and set by the server.

**14/15 `Settings`** (GET response; PATCH takes any subset, e.g. `{ "recipe_params": { "pan-seared-steak": { "sear_per_side_s": 180 } } }`)
```json
{
  "recipe_id": "pan-seared-steak",
  "recipe_params": { "pan-seared-steak": { "sear_per_side_s": 150, "baste_s": 60 } },
  "audio": { "locale": "pt-BR", "pre_alert_s": 15, "reminder_interval_s": 20, "reminder_max": 3, "announce_detections": true },
  "detection": {
    "target_prompts": ["steak", "raw steak", "seared steak"],
    "occluder_prompts": ["hand", "tongs", "spatula"],
    "distractor_prompts": ["frying pan", "plate"],
    "conf_new": 0.05, "conf_keep": 0.05, "min_area": 0.002, "max_area": 0.20,
    "inference_fps": 4, "imgsz": 640
  },
  "tracking": {
    "tracker_buffer_s": 5, "min_hits": 3,
    "enter_confirm_ms": 1000, "exit_confirm_ms": 3000,
    "occlusion_grace_ms": 3000, "lost_timeout_ms": 20000, "removed_timeout_ms": 120000,
    "reid_max_dist": 0.12, "flip_window_ms": 15000, "allow_early_flip": false
  },
  "camera": { "mode": "browser", "device_index": null, "camera_key": null, "url": null, "path": null, "width": 1280, "height": 720, "fps": 30, "rotation": 0, "mirror": false, "loop": true, "realtime": true }
}
```
Client-only preferences (voice URI, rate, volume, mute, theme) live in browser `localStorage`. `recipe_params` are validated against the recipe's min/max (422). `settings.camera` is the persisted last `CameraSelection` (written by `PUT /api/camera`, read-only through PATCH).

**16 `GET /api/cameras`** (server-side devices; empty on WSL2)
```json
{ "cameras": [ { "camera_key": "c920-3f2a", "index": 0, "name": "HD Pro Webcam C920", "path": "/dev/video0", "backend": "V4L2" } ], "hint": null }
```
On WSL2: `{ "cameras": [], "hint": "No cameras visible to the server (WSL2?). Use Browser camera or a Stream URL." }`

**17/18 Camera selection: the five input types.** `PUT /api/camera` takes exactly one shape (discriminated by `mode`):
```json
{ "mode": "browser", "width": 960, "height": 540, "rotation": 0, "mirror": false }
{ "mode": "device", "device_index": 0, "width": 1280, "height": 720, "fps": 30, "rotation": 0, "mirror": false }
{ "mode": "device", "camera_key": "c920-3f2a", "width": 1280, "height": 720, "fps": 30, "rotation": 0, "mirror": false }
{ "mode": "url", "url": "http://192.168.0.12:4747/video", "rotation": 0, "mirror": false }
{ "mode": "url", "url": "rtsp://192.168.0.12:8554/live", "rotation": 0, "mirror": false }
{ "mode": "file", "path": "data/recordings/rehearsal.mp4", "loop": true, "realtime": true, "rotation": 0, "mirror": false }
{ "mode": "test" }
```
| Mode | Input | Validation |
|---|---|---|
| `browser` (**default**) | The frontend's `getUserMedia`; frames arrive via `/ws/ingest` | – |
| `device` | **Numeric index** (`0`, `1`, …) **or** a stable `camera_key` (exactly one) | index 0–63; key must be in `GET /api/cameras` |
| `url` | **Network stream URL**: `http://`, `https://` (MJPEG), `rtsp://`, `rtsps://` (phone apps such as DroidCam `:4747/video` or IP Webcam `:8080/video`; works from WSL2) | scheme whitelist, ≤ 2048 chars; credentials allowed but masked everywhere |
| `file` | **Local video file**: `.mp4`, `.mov`, `.mkv`, `.webm`, `.avi` | relative paths resolve against `KC_DATA_DIR`; absolute paths allowed only when the server binds to localhost; must exist |
| `test` | Synthetic pattern | – |

Omitted fields take the defaults shown in `Settings.camera`. The `CameraState` response:
```json
{ "selection": { "mode": "url", "device_index": null, "camera_key": null, "url": "http://192.168.0.12:4747/video", "path": null, "width": 1280, "height": 720, "fps": 30, "rotation": 0, "mirror": false, "loop": true, "realtime": true }, "zone_key": "url-5e1c", "status": { "state": "connecting", "mode": "url", "source_label": "http://192.168.0.12:4747/video", "camera_key": null, "width": null, "height": null, "fps": null, "error": null } }
```
`zone_key` = the key under which zones are stored for this source: `camera_key` for devices, `url-<hash(host+path)>`, `file-<hash(basename)>`, `browser-<frontend deviceId hash>` (sent as `?device_hash=` on ingest), `test`.

**21 `POST /api/audio/test`**: request `{ "locale": "pt-BR" }` or `{ "locale": null }` → 204, and an `audio` event with key `test` is broadcast.

**22 `POST /api/tts`**: one line, spoken by a local neural voice (Kokoro-82M, the optional `tts` extra). The reply is a mono 16-bit WAV file. `voice` may be omitted or `null` (the language's default); `speed` is 0.5–2.0 (default 1); `text` is 1–500 characters. Repeated requests are answered from an in-memory cache.
```json
{ "text": "Vire o Bife #1 agora.", "lang": "pt-BR", "voice": "pf_dora", "speed": 1.0 }
```
Without the extra or its model files: 503
```json
{ "error": { "code": "tts_unavailable", "message": "Kokoro model files are missing (kokoro-v1.0.onnx, voices-v1.0.bin): run `make install-tts`.", "details": {} } }
```
**23 `GET /api/tts/status`** (always 200). Voice lists are ordered, default first, and empty when unavailable (`engine: "none"`).
```json
{ "available": true, "engine": "kokoro-82m", "voices": { "en-US": ["af_heart", "af_bella", "af_nicole", "af_sarah", "am_michael", "am_fenrir", "am_puck"], "pt-BR": ["pf_dora", "pm_alex", "pm_santa"] } }
```
Speaking the `audio` events is the client's job either way: it uses this endpoint when it's available and the user chose it, and the browser's own speech otherwise.

---

## 3. WebSocket `GET /ws/ingest` (browser camera mode)
- Query: `?device_hash=<8 hex>` (the frontend's hash of its `deviceId`, used for `zone_key`).
- Only valid when `camera.mode = "browser"`. One client at a time.
- **Client → server, binary:** `[uint32 big-endian header_len][header JSON UTF-8][JPEG bytes]`. Header: `{"seq": 812, "client_ts": 1766595900000, "width": 960, "height": 540}` (pixel size of *this JPEG*, informational).
- **Server → client, text:** `{"type": "ack", "seq": 812, "accepted": true}` or `{"type": "ack", "seq": 812, "accepted": false, "reason": "decode_failed"}`.
- **Flow control:** send `n+1` only after ack `n` **and** ≥ `1000 / inference_fps` ms. Ack timeout 2 s → send the latest frame (never a backlog). JPEG quality 0.8, long side ≤ 960 px, unmirrored, max 4 MB.
- Close codes: `4400` malformed frame, `4409` another ingest client active, `4410` camera mode isn't `browser`.

---

## 4. Internal Python interfaces (`backend/shared/`)
These lock **vision ↔ core/api**.

### 4.1 `types.py` (frozen dataclasses, `slots=True`)
```
BBox(x: float, y: float, w: float, h: float)              # normalized [0..1]; helpers: center, area, iou, xyxy, clamp
Appearance(mean_lab: tuple[float, float, float], brown_score: float)
Detection(bbox: BBox, score: float, label: str,
          role: Literal["target", "occluder", "distractor"],
          track_id: int | None, appearance: Appearance | None)
FrameQuality(blur: float, brightness: float, global_motion: float, degraded: bool, reasons: tuple[str, ...])
DetectionFrame(frame_id: int, captured_mono_ms: int, captured_wall_ms: int, width: int, height: int,
               targets: tuple[Detection, ...], occluders: tuple[Detection, ...],
               quality: FrameQuality, inference_ms: int)
CameraInfo(camera_key: str, index: int | None, name: str, path: str | None, backend: str)
SourceSpec(mode: Literal["browser", "device", "url", "file", "test"],
           device_index: int | None, camera_key: str | None, url: str | None, path: str | None,
           width: int, height: int, fps: int, rotation: Literal[0, 90, 180, 270], mirror: bool,
           loop: bool, realtime: bool)                    # == CameraSelection with defaults resolved
VisionConfig(detection: DetectionSettings, tracker_buffer_s: float, jpeg_quality: int, stream_max_side: int)
VisionStatus(camera: CameraStatus, inference: InferenceStatus, stream: StreamStatus)   # == SystemStatus parts
SourceError(Exception)(code: str, message: str)
```
`DetectionSettings`, `CameraStatus`, `InferenceStatus` and `StreamStatus` are the pydantic models from `schemas.py` (shared, not duplicated).

### 4.2 `protocols.py`
```
class Clock(Protocol):
    def mono_ms(self) -> int: ...
    def wall_ms(self) -> int: ...

class VisionPipeline(Protocol):
    async def start(self) -> None: ...
    async def stop(self) -> None: ...
    def configure(self, config: VisionConfig) -> None: ...
    def list_cameras(self) -> list[CameraInfo]: ...
    def select_source(self, spec: SourceSpec) -> None: ...          # validates synchronously (raises SourceError), opens async
    def subscribe(self, cb: Callable[[DetectionFrame], None]) -> Callable[[], None]: ...  # cb on the event-loop thread
    def latest_jpeg(self) -> tuple[int, bytes] | None: ...
    async def next_jpeg(self, after_frame_id: int) -> tuple[int, bytes]: ...
    def ingest(self, jpeg: bytes, client_ts: int, seq: int) -> bool: ...
    def status(self) -> VisionStatus: ...
```
Factory: `backend.vision.create_pipeline(config: VisionConfig, clock: Clock) -> VisionPipeline`.
Threading: implementations may use threads/processes internally, but `subscribe` callbacks run on the asyncio loop thread and every method is safe to call from it. Core/API's `SimulatedVisionPipeline` (`backend/core/sim/`) implements the same protocol.

---

## 5. Behavioral invariants (binding on core; tested by scenario tests)
1. **Absence never ends a zone.** A steak's confirmed zone changes only on *positive evidence*: it's detected inside another zone (or in no zone, in transit) continuously for `exit_confirm_ms` (3 s). Missed detections alone move it through `visible → occluded → lost` but **never** change `zone_id`.
2. **Occlusion grace.** A steak not detected for ≤ `occlusion_grace_ms` (3 s), or for any duration while an occluder (hand/tongs/spatula) or another steak's box covers its last bbox, is `occluded`. Its zone, step and timer are unchanged.
3. **Timers never reset because of occlusion, loss or ID changes.** A step timer only resets on a step transition (flip/move/manual action/undo).
4. **Timers keep running** while `occluded` or `lost` in a cooking zone. They **pause only** after confirmed entry (`enter_confirm_ms`) into a **non-cooking** zone, or when the session is paused. A steak `lost` for `removed_timeout_ms` (120 s) with no ReID becomes `removed` and its timer stops.
5. **Steak identity survives tracker ID changes.** A new tracker ID appearing within `reid_max_dist` of an `occluded`/`lost` steak in the same zone (or in that steak's expected `to_zone_id`) is bound to that steak (`track_rebound` event). **No new steak is created while a ReID candidate exists.**
6. **No false flips from occlusion before the due time.** Before `pending_action = flip`, a disturbance never advances the step unless `allow_early_flip = true` (default **false**). After it's due, a disturbance that ends within `flip_window_ms` with the steak back near its previous position counts as the flip.
7. **One-frame detections never create steaks** (`min_hits` within `1.5 × min_hits / inference_fps` s).
8. **Degraded scene freezes zone transitions** (timers continue).

---

## 6. Fixtures (frozen)
`contract/fixtures/index.json` lists every fixture with the model it must validate against.
- `messages/` (full WS envelopes): `hello`, `state.idle`, `state.cooking` (= §1.5), `state.flip-due`, `audio.flip-now`, `audio.flip-now.pt-BR`, `event.track-rebound`, `status`, `error`, `pong`.
- `rest/` (bodies): `health`, `session-start`, `recipes`, `recipe.pan-seared-steak`, `zones`, `zones.uncalibrated`, `settings` (= the code defaults), `settings.patch`, `cameras`, `cameras.wsl2`, `camera-state`, `camera-selection.{browser,device-index,device-key,url-http,url-rtsp,file,test}`, `steak-action.<action>` (8), `audio-test`, `tts`, `tts-status`, `error.{session_running,validation_error,camera_unavailable,tts_unavailable}`.
- `invalid/`: payloads that **must be rejected** (pixel coordinates, out-of-frame box, self-intersecting / 2-point polygon, device with both or neither of index/key, bad URL scheme, bad file extension, unknown action, unknown settings key).

Checked by `backend/shared/tests/test_contract_fixtures.py` (pydantic, including byte-exact round-trips of server output) and `frontend/src/contract/contract.test.ts` (Ajv against `contract/schema/contract.schema.json`). Generated artifacts are kept in sync by `uv run python scripts/export_contract.py` (`--check` in CI).

---

## 7. Type reference (normative; TS notation, mirrors `schemas.py`)
```ts
type Ms = number;              // integer duration in ms
type EpochMs = number;         // integer server wall-clock epoch ms
type Norm = number;            // float, 0.0 ≤ n ≤ 1.0
type HexColor = string;        // "#RRGGBB"
type ZoneId = string;          // ^[a-z][a-z0-9_-]{0,31}$
type SteakId = string;         // ^steak-[1-9][0-9]*$
type Ulid = string;

interface BBox { x: Norm; y: Norm; w: Norm; h: Norm }           // w,h > 0; x+w ≤ 1; y+h ≤ 1
interface PolygonShape { type: "polygon"; points: [Norm, Norm][] } // 3..32 points

// ---- WebSocket
interface Envelope<T extends string, P> { v: 1; type: T; seq: number; ts: EpochMs; payload: P }
interface ClientPing { v: 1; type: "ping"; ts: number }
type CameraMode = "browser" | "device" | "url" | "file" | "test";
interface Hello {
  protocol_version: string; server_version: string; session_id: Ulid;
  capabilities: { camera_modes: CameraMode[]; vision: "real" | "sim" | "none"; detector: string | null; tts_engines: ("browser" | "server")[] };
  locale: string;
}
type SessionStatus = "idle" | "running" | "paused" | "finished";
interface SessionInfo { id: Ulid; status: SessionStatus; recipe_id: string; recipe_name: string; started_at: EpochMs | null; paused_at: EpochMs | null }
interface FrameInfo { frame_id: number; captured_at: EpochMs; width: number; height: number }
interface ZoneLive { id: ZoneId; label: string; color: HexColor; cooking: boolean; steak_count: number }
interface Occluder { bbox: BBox; kind: "hand" | "tongs" | "spatula" | "other"; score: number }
type SceneReason = "blur" | "dark" | "overexposed" | "global_motion" | "no_signal";
interface Scene { degraded: boolean; reasons: SceneReason[]; camera_moved: boolean }
type Presence = "visible" | "occluded" | "lost";
type Phase = "waiting" | "cooking" | "action_due" | "paused" | "done" | "removed";
type ActionKind = "flip" | "move" | "remove" | "custom";
interface StepRef { id: string; label: string; index: number; count: number; side: number | null }
interface Timer { step_id: string; duration_ms: Ms; elapsed_ms: Ms; remaining_ms: Ms; overdue_ms: Ms; running: boolean; as_of: EpochMs }
interface PendingAction { kind: ActionKind; label: string; to_zone_id: ZoneId | null; due_since: EpochMs }
interface Attention { reason: "action_overdue" | "lost" | "unexpected_zone" | "skipped_step" | "low_confidence" | "too_many_steaks"; message: string }
type EndedBy = "auto_flip" | "manual_flip" | "auto_move" | "manual_move" | "manual" | "skipped" | "undo" | "removed";
interface StepRecord { step_id: string; started_at: EpochMs; ended_at: EpochMs; duration_ms: Ms; ended_by: EndedBy }
interface Steak {
  id: SteakId; number: number; label: string; track_id: number | null;
  bbox: BBox; confidence: number; presence: Presence; last_seen_at: EpochMs;
  zone_id: ZoneId | null; phase: Phase; step: StepRef; timer: Timer | null;
  pending_action: PendingAction | null; attention: Attention | null; history: StepRecord[];
}
interface NextAction { steak_ids: SteakId[]; kind: ActionKind; text: string; urgency: "now" | "soon" | "info"; due_at: EpochMs | null }
interface ChecklistItem { id: string; steak_id: SteakId | null; step_id: string | null; label: string; status: "done" | "active" | "due" | "upcoming" | "skipped"; timer: Timer | null; completed_at: EpochMs | null }
interface SessionState {
  session: SessionInfo; frame: FrameInfo | null; zones: ZoneLive[]; steaks: Steak[];
  occluders: Occluder[]; next_action: NextAction | null; checklist: ChecklistItem[]; scene: Scene;
}
interface AudioEvent {
  id: Ulid; key: string; params: Record<string, string | number>; text: string; locale: string;
  priority: "info" | "normal" | "urgent"; chime: boolean; steak_ids: SteakId[];
  dedupe_key: string; created_at: EpochMs; expires_at: EpochMs;
}
interface DomainEvent { id: Ulid; at: EpochMs; kind: string; steak_id: SteakId | null; data: Record<string, string | number | boolean | null>; text: string }
type CameraRunState = "idle" | "connecting" | "live" | "no_signal" | "error";
interface CameraStatus { state: CameraRunState; mode: CameraMode; source_label: string | null; camera_key: string | null; width: number | null; height: number | null; fps: number | null; error: string | null }
interface InferenceStatus { fps: number; latency_ms_p50: number; latency_ms_p95: number; model: string | null; imgsz: number; device: "cpu" | "cuda" | "mps" | "openvino" | "onnx"; error: string | null }
interface StreamStatus { fps: number; clients: number }
interface SystemStatus { camera: CameraStatus; inference: InferenceStatus; stream: StreamStatus; server: { uptime_s: number; cpu_percent: number | null } }
interface ErrorPayload { code: string; message: string; recoverable: boolean }
interface Pong { client_ts: number }

// ---- REST
interface ApiError { error: { code: string; message: string; details: Record<string, unknown> } }
interface Health { status: "ok" | "degraded"; version: string; protocol_version: string; vision: "real" | "sim" | "none" }
interface StartSessionRequest { recipe_id: string | null }
type SteakActionRequest =
  | { action: "mark_flipped" } | { action: "mark_moved"; to_zone_id: ZoneId }
  | { action: "adjust_time"; delta_ms: Ms } | { action: "skip_step" } | { action: "restart_step" }
  | { action: "undo" } | { action: "dismiss" } | { action: "swap_with"; other_steak_id: SteakId };
interface RecipeSummary { id: string; version: number; name: string; description: string; zone_ids: ZoneId[]; step_count: number; locales: string[] }
interface RecipeList { recipes: RecipeSummary[] }
interface RecipeZone { id: ZoneId; label: string; color: HexColor; cooking: boolean }
interface RecipeParam { id: string; label: string; unit: "s"; default: number; min: number; max: number; step: number; presets: number[] }
interface RecipeStep { id: string; label: string; zone_id: ZoneId; kind: "hold" | "timed"; duration_param: string | null; side: number | null; on_complete: { action: ActionKind; to_zone_id: ZoneId | null } | null }
interface Recipe { id: string; version: number; name: string; description: string; object: { label: string }; zones: RecipeZone[]; params: RecipeParam[]; steps: RecipeStep[]; locales: string[] }
interface Zone { id: ZoneId; label: string; color: HexColor; shape: PolygonShape | null }
interface ZoneConfig { camera_key: string; zones: Zone[]; reference_frame_id: number | null; updated_at: EpochMs | null }
interface CameraSelection {
  mode: CameraMode; device_index: number | null; camera_key: string | null; url: string | null; path: string | null;
  width: number; height: number; fps: number; rotation: 0 | 90 | 180 | 270; mirror: boolean; loop: boolean; realtime: boolean;
}   // request: only the mode-relevant fields are required (pydantic discriminated union); response: all fields present
interface CameraInfo { camera_key: string; index: number | null; name: string; path: string | null; backend: string }
interface CameraList { cameras: CameraInfo[]; hint: string | null }
interface CameraState { selection: CameraSelection; zone_key: string; status: CameraStatus }
interface Settings {
  recipe_id: string;
  recipe_params: Record<string, Record<string, number>>;
  audio: { locale: string; pre_alert_s: number; reminder_interval_s: number; reminder_max: number; announce_detections: boolean };
  detection: { target_prompts: string[]; occluder_prompts: string[]; distractor_prompts: string[]; conf_new: number; conf_keep: number; min_area: number; max_area: number; inference_fps: number; imgsz: 320 | 416 | 480 | 640 | 800 };
  tracking: { tracker_buffer_s: number; min_hits: number; enter_confirm_ms: Ms; exit_confirm_ms: Ms; occlusion_grace_ms: Ms; lost_timeout_ms: Ms; removed_timeout_ms: Ms; reid_max_dist: Norm; flip_window_ms: Ms; allow_early_flip: boolean };
  camera: CameraSelection;
}
interface AudioTestRequest { locale: string | null }
type TtsLang = "en-US" | "pt-BR";
interface TtsRequest { text: string; lang: TtsLang; voice?: string | null; speed?: number }
interface TtsStatus { available: boolean; engine: "kokoro-82m" | "none"; voices: Record<TtsLang, string[]> }
```
