"""Wire models for the kitchen-copilot REST + WebSocket contract (protocol v1).

This module IS the contract in code. It must match ``docs/CONTRACT.md`` §7 exactly.
FROZEN after Phase 1: change it only through a contract change request (CCR), then run
``uv run python scripts/export_contract.py`` to regenerate the JSON Schema and TS types.

Conventions (CONTRACT §0):
* snake_case keys; every field is always present ("no value" = ``null``).
* geometry is normalized to [0, 1], origin top-left, relative to the oriented frame.
* ``*_at`` = server wall-clock epoch ms, ``*_ms`` = durations in ms, ``*_s`` = seconds.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, StringConstraints, model_validator

PROTOCOL_VERSION = "1.0"
PROTOCOL_MAJOR = 1

# --------------------------------------------------------------------------- primitives

Ms = Annotated[int, Field(description="Integer duration in milliseconds")]
EpochMs = Annotated[int, Field(ge=0, description="Server wall-clock epoch milliseconds")]
Norm = Annotated[float, Field(ge=0.0, le=1.0, description="Normalized coordinate in [0, 1]")]
HexColor = Annotated[str, Field(pattern=r"^#[0-9A-Fa-f]{6}$")]
ZoneId = Annotated[str, Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")]
SteakId = Annotated[str, Field(pattern=r"^steak-[1-9][0-9]*$")]
Ulid = Annotated[str, Field(pattern=r"^[0-9A-HJKMNP-TV-Z]{26}$")]
Locale = Annotated[
    str, Field(pattern=r"^[a-z]{2,3}(-[A-Z]{2})?$", description="BCP-47 tag, e.g. en-US, pt-BR")
]

_EPS = 1e-6


class ContractModel(BaseModel):
    """Base for all wire models: strict keys, all fields required in serialized form."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_serialization_defaults_required=True,
        populate_by_name=True,
    )


# --------------------------------------------------------------------------- geometry


class BBox(ContractModel):
    """Axis-aligned box, normalized: top-left corner + size."""

    x: Norm
    y: Norm
    w: Annotated[float, Field(gt=0.0, le=1.0)]
    h: Annotated[float, Field(gt=0.0, le=1.0)]

    @model_validator(mode="after")
    def _inside_frame(self) -> BBox:
        if self.x + self.w > 1.0 + _EPS or self.y + self.h > 1.0 + _EPS:
            raise ValueError("bbox must lie inside the frame (x + w <= 1 and y + h <= 1)")
        return self


Point = tuple[Norm, Norm]


def _segments_intersect(p1: Point, p2: Point, q1: Point, q2: Point) -> bool:
    def orient(a: Point, b: Point, c: Point) -> float:
        return (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])

    d1, d2 = orient(q1, q2, p1), orient(q1, q2, p2)
    d3, d4 = orient(p1, p2, q1), orient(p1, p2, q2)
    return (d1 * d2 < 0) and (d3 * d4 < 0)


class PolygonShape(ContractModel):
    """Simple polygon (3..32 normalized points, either winding, no self-intersection)."""

    type: Literal["polygon"] = "polygon"
    points: Annotated[list[Point], Field(min_length=3, max_length=32)]

    @model_validator(mode="after")
    def _simple_and_non_degenerate(self) -> PolygonShape:
        pts = self.points
        n = len(pts)
        area = 0.5 * abs(
            sum(pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1] for i in range(n))
        )
        if area < 0.001:
            raise ValueError("polygon area must be >= 0.001 of the frame")
        edges = [(pts[i], pts[(i + 1) % n]) for i in range(n)]
        for i in range(n):
            for j in range(i + 1, n):
                if j == i + 1 or (i == 0 and j == n - 1):
                    continue  # adjacent edges share a vertex
                if _segments_intersect(*edges[i], *edges[j]):
                    raise ValueError("polygon must not self-intersect")
        return self


# --------------------------------------------------------------------------- enums

CameraMode = Literal["browser", "device", "url", "file", "test"]
VisionKind = Literal["real", "sim", "none"]
SessionStatus = Literal["idle", "running", "paused", "finished"]
SceneReason = Literal["blur", "dark", "overexposed", "global_motion", "no_signal"]
Presence = Literal["visible", "occluded", "lost"]
Phase = Literal["waiting", "cooking", "action_due", "paused", "done", "removed"]
ActionKind = Literal["flip", "move", "remove", "custom"]
AttentionReason = Literal[
    "action_overdue", "lost", "unexpected_zone", "skipped_step", "low_confidence", "too_many_steaks"
]
EndedBy = Literal[
    "auto_flip", "manual_flip", "auto_move", "manual_move", "manual", "skipped", "undo", "removed"
]
ChecklistStatus = Literal["done", "active", "due", "upcoming", "skipped"]
AudioPriority = Literal["info", "normal", "urgent"]
CameraRunState = Literal["idle", "connecting", "live", "no_signal", "error"]
InferenceDevice = Literal["cpu", "cuda", "mps", "openvino", "onnx"]
OccluderKind = Literal["hand", "tongs", "spatula", "other"]
Rotation = Literal[0, 90, 180, 270]

# --------------------------------------------------------------------------- hello


class Capabilities(ContractModel):
    camera_modes: list[CameraMode]
    vision: VisionKind
    detector: str | None
    tts_engines: list[Literal["browser", "server"]]


class Hello(ContractModel):
    protocol_version: str
    server_version: str
    session_id: Ulid
    capabilities: Capabilities
    locale: Locale


# --------------------------------------------------------------------------- session state


class SessionInfo(ContractModel):
    id: Ulid
    status: SessionStatus
    recipe_id: str
    recipe_name: str
    started_at: EpochMs | None
    paused_at: EpochMs | None


class FrameInfo(ContractModel):
    frame_id: Annotated[int, Field(ge=0)]
    captured_at: EpochMs
    width: Annotated[int, Field(gt=0, description="Informational only; geometry is normalized")]
    height: Annotated[int, Field(gt=0, description="Informational only; geometry is normalized")]


class ZoneLive(ContractModel):
    id: ZoneId
    label: str
    color: HexColor
    cooking: bool
    steak_count: Annotated[int, Field(ge=0)]


class Occluder(ContractModel):
    bbox: BBox
    kind: OccluderKind
    score: Annotated[float, Field(ge=0.0, le=1.0)]


class Scene(ContractModel):
    degraded: bool
    reasons: list[SceneReason]
    camera_moved: bool


class StepRef(ContractModel):
    id: str
    label: str
    index: Annotated[int, Field(ge=0, description="0-based index into the recipe's steps")]
    count: Annotated[int, Field(ge=1)]
    side: int | None


class Timer(ContractModel):
    """Server-authoritative timer. Display: elapsed = elapsed_ms + (running ? server_now - as_of : 0)."""

    step_id: str
    duration_ms: Annotated[int, Field(ge=0)]
    elapsed_ms: Annotated[int, Field(ge=0)]
    remaining_ms: Annotated[int, Field(ge=0)]
    overdue_ms: Annotated[int, Field(ge=0)]
    running: bool
    as_of: EpochMs


class PendingAction(ContractModel):
    kind: ActionKind
    label: str
    to_zone_id: ZoneId | None
    due_since: EpochMs


class Attention(ContractModel):
    reason: AttentionReason
    message: str


class StepRecord(ContractModel):
    step_id: str
    started_at: EpochMs
    ended_at: EpochMs
    duration_ms: Annotated[int, Field(ge=0)]
    ended_by: EndedBy


class Steak(ContractModel):
    id: SteakId
    number: Annotated[int, Field(ge=1)]
    label: str
    track_id: int | None
    bbox: BBox
    confidence: Annotated[float, Field(ge=0.0, le=1.0)]
    presence: Presence
    last_seen_at: EpochMs
    zone_id: ZoneId | None
    phase: Phase
    step: StepRef
    timer: Timer | None
    pending_action: PendingAction | None
    attention: Attention | None
    history: list[StepRecord]


class NextAction(ContractModel):
    steak_ids: list[SteakId]
    kind: ActionKind
    text: str
    urgency: Literal["now", "soon", "info"]
    due_at: EpochMs | None


class ChecklistItem(ContractModel):
    id: str
    steak_id: SteakId | None
    step_id: str | None
    label: str
    status: ChecklistStatus
    timer: Timer | None
    completed_at: EpochMs | None


class SessionState(ContractModel):
    session: SessionInfo
    frame: FrameInfo | None
    zones: list[ZoneLive]
    steaks: list[Steak]
    occluders: list[Occluder]
    next_action: NextAction | None
    checklist: list[ChecklistItem]
    scene: Scene


# --------------------------------------------------------------------------- audio / events


class AudioEvent(ContractModel):
    id: Ulid
    key: str
    params: dict[str, str | int | float]
    text: str
    locale: Locale
    priority: AudioPriority
    chime: bool
    steak_ids: list[SteakId]
    dedupe_key: str
    created_at: EpochMs
    expires_at: EpochMs


class DomainEvent(ContractModel):
    id: Ulid
    at: EpochMs
    kind: Literal[
        "steak_created",
        "zone_entered",
        "zone_left",
        "presence_changed",
        "step_started",
        "step_completed",
        "action_due",
        "flip_detected",
        "steak_lost",
        "steak_found",
        "steak_removed",
        "steak_dismissed",
        "track_rebound",
        "labels_swapped",
        "undo",
        "session_status",
        "scene_degraded",
        "scene_ok",
    ]
    steak_id: SteakId | None
    data: dict[str, str | int | float | bool | None]
    text: str


# --------------------------------------------------------------------------- system status


class CameraStatus(ContractModel):
    state: CameraRunState
    mode: CameraMode
    source_label: str | None = Field(description="Never contains credentials (rtsp://***@host)")
    camera_key: str | None
    width: int | None
    height: int | None
    fps: float | None
    error: str | None


class InferenceStatus(ContractModel):
    fps: Annotated[float, Field(ge=0)]
    latency_ms_p50: Annotated[float, Field(ge=0)]
    latency_ms_p95: Annotated[float, Field(ge=0)]
    model: str | None
    imgsz: int
    device: InferenceDevice
    error: str | None  # detector problem (download, prompts, inference); camera problems are in CameraStatus


class StreamStatus(ContractModel):
    fps: Annotated[float, Field(ge=0)]
    clients: Annotated[int, Field(ge=0)]


class ServerStatus(ContractModel):
    uptime_s: Annotated[float, Field(ge=0)]
    cpu_percent: float | None


class SystemStatus(ContractModel):
    camera: CameraStatus
    inference: InferenceStatus
    stream: StreamStatus
    server: ServerStatus


class ErrorPayload(ContractModel):
    code: str
    message: str
    recoverable: bool


class Pong(ContractModel):
    client_ts: int


# --------------------------------------------------------------------------- WS envelopes


class _Envelope(ContractModel):
    v: Literal[1] = 1
    seq: Annotated[int, Field(ge=0)]
    ts: EpochMs


class HelloMessage(_Envelope):
    type: Literal["hello"] = "hello"
    payload: Hello


class StateMessage(_Envelope):
    type: Literal["state"] = "state"
    payload: SessionState


class AudioMessage(_Envelope):
    type: Literal["audio"] = "audio"
    payload: AudioEvent


class EventMessage(_Envelope):
    type: Literal["event"] = "event"
    payload: DomainEvent


class StatusMessage(_Envelope):
    type: Literal["status"] = "status"
    payload: SystemStatus


class ErrorMessage(_Envelope):
    type: Literal["error"] = "error"
    payload: ErrorPayload


class PongMessage(_Envelope):
    type: Literal["pong"] = "pong"
    payload: Pong


class ServerMessage(
    RootModel[
        Annotated[
            HelloMessage
            | StateMessage
            | AudioMessage
            | EventMessage
            | StatusMessage
            | ErrorMessage
            | PongMessage,
            Field(discriminator="type"),
        ]
    ]
):
    """Any server → client message on ``/ws``."""


class ClientPing(ContractModel):
    v: Literal[1] = 1
    type: Literal["ping"] = "ping"
    ts: int


# --------------------------------------------------------------------------- REST: misc


class ApiErrorBody(ContractModel):
    code: str
    message: str
    details: dict[str, Any]


class ApiError(ContractModel):
    error: ApiErrorBody


class Health(ContractModel):
    status: Literal["ok", "degraded"]
    version: str
    protocol_version: str
    vision: VisionKind


class StartSessionRequest(ContractModel):
    recipe_id: str | None = None


class AudioTestRequest(ContractModel):
    locale: Locale | None = None


# --------------------------------------------------------------------------- REST: server speech

TtsLang = Literal["en-US", "pt-BR"]


class TtsRequest(ContractModel):
    """``POST /api/tts``: one line to speak. The reply is ``audio/wav``."""

    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    lang: TtsLang
    voice: str | None = None  # default: the language's first voice
    speed: Annotated[float, Field(ge=0.5, le=2.0)] = 1.0


class TtsStatus(ContractModel):
    available: bool
    engine: Literal["kokoro-82m", "none"]
    voices: dict[TtsLang, list[str]]  # default first; empty lists when unavailable


# --------------------------------------------------------------------------- REST: steak actions


class MarkFlippedAction(ContractModel):
    action: Literal["mark_flipped"]


class MarkMovedAction(ContractModel):
    action: Literal["mark_moved"]
    to_zone_id: ZoneId


class AdjustTimeAction(ContractModel):
    action: Literal["adjust_time"]
    delta_ms: Annotated[int, Field(le=600_000)]


class SkipStepAction(ContractModel):
    action: Literal["skip_step"]


class RestartStepAction(ContractModel):
    action: Literal["restart_step"]


class UndoAction(ContractModel):
    action: Literal["undo"]


class DismissAction(ContractModel):
    action: Literal["dismiss"]


class SwapWithAction(ContractModel):
    action: Literal["swap_with"]
    other_steak_id: SteakId


class SteakActionRequest(
    RootModel[
        Annotated[
            MarkFlippedAction
            | MarkMovedAction
            | AdjustTimeAction
            | SkipStepAction
            | RestartStepAction
            | UndoAction
            | DismissAction
            | SwapWithAction,
            Field(discriminator="action"),
        ]
    ]
):
    """Body of ``POST /api/session/steaks/{steak_id}/actions``."""


# --------------------------------------------------------------------------- REST: recipes


class RecipeSummary(ContractModel):
    id: str
    version: Annotated[int, Field(ge=1)]
    name: str
    description: str
    zone_ids: list[ZoneId]
    step_count: Annotated[int, Field(ge=1)]
    locales: list[Locale]


class RecipeList(ContractModel):
    recipes: list[RecipeSummary]


class RecipeObject(ContractModel):
    label: str


class RecipeZone(ContractModel):
    id: ZoneId
    label: str
    color: HexColor
    cooking: bool


class RecipeParam(ContractModel):
    id: str
    label: str
    unit: Literal["s"]
    default: int
    min: int
    max: int
    step: Annotated[int, Field(ge=1)]
    presets: list[int]

    @model_validator(mode="after")
    def _range(self) -> RecipeParam:
        if not (self.min <= self.default <= self.max):
            raise ValueError("param default must be within [min, max]")
        return self


class StepCompletion(ContractModel):
    action: ActionKind
    to_zone_id: ZoneId | None


class RecipeStep(ContractModel):
    id: str
    label: str
    zone_id: ZoneId
    kind: Literal["hold", "timed"]
    duration_param: str | None
    side: int | None
    on_complete: StepCompletion | None


class Recipe(ContractModel):
    id: str
    version: Annotated[int, Field(ge=1)]
    name: str
    description: str
    object: RecipeObject
    zones: list[RecipeZone]
    params: list[RecipeParam]
    steps: Annotated[list[RecipeStep], Field(min_length=1)]
    locales: list[Locale]


# --------------------------------------------------------------------------- REST: zones


class Zone(ContractModel):
    id: ZoneId
    label: str
    color: HexColor
    shape: PolygonShape | None


class ZoneConfig(ContractModel):
    camera_key: str
    zones: list[Zone]
    reference_frame_id: int | None
    updated_at: EpochMs | None


# --------------------------------------------------------------------------- REST: camera


class CameraSelection(ContractModel):
    """Fully-resolved camera selection (responses, ``Settings.camera``)."""

    mode: CameraMode = "browser"
    device_index: Annotated[int, Field(ge=0, le=63)] | None = None
    camera_key: str | None = None
    url: Annotated[str, Field(max_length=2048)] | None = None
    path: str | None = None
    width: Annotated[int, Field(gt=0)] = 1280
    height: Annotated[int, Field(gt=0)] = 720
    fps: Annotated[int, Field(gt=0, le=120)] = 30
    rotation: Rotation = 0
    mirror: bool = False
    loop: bool = True
    realtime: bool = True


class _SelectionBase(ContractModel):
    rotation: Rotation = 0
    mirror: bool = False


class BrowserSelection(_SelectionBase):
    mode: Literal["browser"]
    width: Annotated[int, Field(gt=0)] = 960
    height: Annotated[int, Field(gt=0)] = 540


class DeviceSelection(_SelectionBase):
    mode: Literal["device"]
    device_index: Annotated[int, Field(ge=0, le=63)] | None = None
    camera_key: str | None = None
    width: Annotated[int, Field(gt=0)] = 1280
    height: Annotated[int, Field(gt=0)] = 720
    fps: Annotated[int, Field(gt=0, le=120)] = 30

    @model_validator(mode="after")
    def _exactly_one(self) -> DeviceSelection:
        if (self.device_index is None) == (self.camera_key is None):
            raise ValueError("device mode needs exactly one of device_index or camera_key")
        return self


URL_SCHEMES = ("http://", "https://", "rtsp://", "rtsps://")
FILE_EXTENSIONS = (".mp4", ".mov", ".mkv", ".webm", ".avi")


class UrlSelection(_SelectionBase):
    mode: Literal["url"]
    url: Annotated[str, Field(max_length=2048)]

    @model_validator(mode="after")
    def _scheme(self) -> UrlSelection:
        if not self.url.lower().startswith(URL_SCHEMES):
            raise ValueError(f"url scheme must be one of {', '.join(URL_SCHEMES)}")
        return self


class FileSelection(_SelectionBase):
    mode: Literal["file"]
    path: Annotated[str, Field(min_length=1, max_length=1024)]
    loop: bool = True
    realtime: bool = True

    @model_validator(mode="after")
    def _extension(self) -> FileSelection:
        if not self.path.lower().endswith(FILE_EXTENSIONS):
            raise ValueError(f"file must be one of {', '.join(FILE_EXTENSIONS)}")
        return self


class TestSelection(_SelectionBase):
    mode: Literal["test"]


class CameraSelectionRequest(
    RootModel[
        Annotated[
            BrowserSelection | DeviceSelection | UrlSelection | FileSelection | TestSelection,
            Field(discriminator="mode"),
        ]
    ]
):
    """Body of ``PUT /api/camera`` (discriminated by ``mode``)."""


class CameraInfo(ContractModel):
    camera_key: str
    index: int | None
    name: str
    path: str | None
    backend: str


class CameraList(ContractModel):
    cameras: list[CameraInfo]
    hint: str | None


class CameraState(ContractModel):
    selection: CameraSelection
    zone_key: str
    status: CameraStatus


# --------------------------------------------------------------------------- REST: settings


class AudioSettings(ContractModel):
    locale: Locale = "pt-BR"
    pre_alert_s: Annotated[int, Field(ge=0, le=120)] = 15
    reminder_interval_s: Annotated[int, Field(ge=5, le=300)] = 20
    reminder_max: Annotated[int, Field(ge=0, le=10)] = 3
    announce_detections: bool = True


class DetectionSettings(ContractModel):
    target_prompts: Annotated[list[str], Field(min_length=1)] = ["steak", "raw steak", "seared steak"]
    occluder_prompts: list[str] = ["hand", "tongs", "spatula"]
    distractor_prompts: list[str] = ["frying pan", "plate"]
    conf_new: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05
    conf_keep: Annotated[float, Field(ge=0.0, le=1.0)] = 0.05
    min_area: Annotated[float, Field(ge=0.0, le=1.0)] = 0.002
    max_area: Annotated[float, Field(ge=0.0, le=1.0)] = 0.20
    inference_fps: Annotated[float, Field(gt=0, le=30)] = 4
    imgsz: Literal[320, 416, 480, 640, 800] = 640


class TrackingSettings(ContractModel):
    tracker_buffer_s: Annotated[float, Field(gt=0, le=60)] = 5
    min_hits: Annotated[int, Field(ge=1, le=30)] = 3
    enter_confirm_ms: Annotated[int, Field(ge=0)] = 1000
    exit_confirm_ms: Annotated[int, Field(ge=0)] = 3000
    occlusion_grace_ms: Annotated[int, Field(ge=0)] = 3000
    lost_timeout_ms: Annotated[int, Field(ge=0)] = 20000
    removed_timeout_ms: Annotated[int, Field(ge=0)] = 120000
    reid_max_dist: Norm = 0.12
    flip_window_ms: Annotated[int, Field(ge=0)] = 15000
    allow_early_flip: bool = False


class Settings(ContractModel):
    recipe_id: str = "pan-seared-steak"
    recipe_params: dict[str, dict[str, int]] = {"pan-seared-steak": {"sear_per_side_s": 150, "baste_s": 60}}
    audio: AudioSettings = AudioSettings()
    detection: DetectionSettings = DetectionSettings()
    tracking: TrackingSettings = TrackingSettings()
    camera: CameraSelection = CameraSelection()


# --------------------------------------------------------------------------- registry

#: Models exported to JSON Schema / TypeScript, with the schema mode used for each.
#: Requests use "validation" (optional fields with defaults stay optional for clients);
#: everything else uses "serialization" (every field required, as sent by the server).
EXPORTED_MODELS: tuple[tuple[type[BaseModel], Literal["validation", "serialization"]], ...] = (
    (ServerMessage, "serialization"),
    (ClientPing, "serialization"),
    (Hello, "serialization"),
    (SessionState, "serialization"),
    (AudioEvent, "serialization"),
    (DomainEvent, "serialization"),
    (SystemStatus, "serialization"),
    (ErrorPayload, "serialization"),
    (Pong, "serialization"),
    (ApiError, "serialization"),
    (Health, "serialization"),
    (RecipeList, "serialization"),
    (Recipe, "serialization"),
    (ZoneConfig, "serialization"),
    (Settings, "serialization"),
    (CameraList, "serialization"),
    (CameraState, "serialization"),
    (StartSessionRequest, "validation"),
    (AudioTestRequest, "validation"),
    (TtsRequest, "validation"),
    (TtsStatus, "serialization"),
    (SteakActionRequest, "validation"),
    (CameraSelectionRequest, "validation"),
)
