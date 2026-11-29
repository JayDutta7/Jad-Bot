"""Request & path validation layer (uses Pydantic if installed, with strict stdlib fallback)."""
from __future__ import annotations
import math
import os
import re
from dataclasses import dataclass
from typing import Iterable, Optional

try:
    from pydantic import BaseModel, Field, ValidationError as PydanticValidationError, field_validator  # type: ignore
    HAS_PYDANTIC = True
except ImportError:
    HAS_PYDANTIC = False
    BaseModel = object  # type: ignore
    PydanticValidationError = ValueError  # type: ignore


class SchemaValidationError(ValueError):
    """Raised when request payload or domain input fails validation."""


def validate_coordinates(lat: object, lon: object) -> tuple[float, float]:
    """Validates geographic coordinates are finite numbers within [-90, 90] and [-180, 180]."""
    if isinstance(lat, bool) or isinstance(lon, bool):
        raise SchemaValidationError("Coordinates must be numeric, not boolean.")
    try:
        lat_f = float(lat)  # type: ignore[arg-type]
        lon_f = float(lon)  # type: ignore[arg-type]
    except (TypeError, ValueError) as exc:
        raise SchemaValidationError("Coordinates must be valid numbers.") from exc

    if not (math.isfinite(lat_f) and math.isfinite(lon_f)):
        raise SchemaValidationError("Coordinates must be finite numbers.")
    if not (-90.0 <= lat_f <= 90.0):
        raise SchemaValidationError("Latitude must be between -90 and 90 degrees.")
    if not (-180.0 <= lon_f <= 180.0):
        raise SchemaValidationError("Longitude must be between -180 and 180 degrees.")
    return lat_f, lon_f


def validate_safe_path(
    file_path: str,
    allowed_dirs: Optional[Iterable[str]] = None,
    allowed_extensions: Optional[Iterable[str]] = None,
) -> str:
    """Canonicalizes a path and enforces optional directory containment and extension allowlists."""
    if not isinstance(file_path, str) or not file_path.strip():
        raise SchemaValidationError("File path must be a non-empty string.")
    if "\x00" in file_path:
        raise SchemaValidationError("Invalid null byte in file path.")

    resolved = os.path.realpath(file_path.strip())

    if allowed_extensions is not None:
        ext = os.path.splitext(resolved)[1].lower()
        normalized_exts = {e.lower() if e.startswith(".") else f".{e.lower()}" for e in allowed_extensions}
        if ext not in normalized_exts:
            raise SchemaValidationError(f"Unsupported file extension '{ext}'.")

    if allowed_dirs is not None:
        dirs = [os.path.realpath(d) for d in allowed_dirs]
        allowed = any(
            resolved == d or resolved.startswith(d.rstrip(os.sep) + os.sep)
            for d in dirs
        )
        if not allowed:
            raise SchemaValidationError("Path escapes allowed directory boundaries.")

    return resolved


if HAS_PYDANTIC:

    class ChatRequest(BaseModel):
        message: str = Field(..., min_length=1, max_length=1000)

        @field_validator("message")
        @classmethod
        def _clean_message(cls, v: str) -> str:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Empty message")
            return cleaned

    class SpeakRequest(BaseModel):
        text: str = Field(..., min_length=1, max_length=1000)

        @field_validator("text")
        @classmethod
        def _clean_text(cls, v: str) -> str:
            cleaned = v.strip()
            if not cleaned:
                raise ValueError("Empty text")
            return cleaned

    class LocationRequest(BaseModel):
        latitude: Optional[float] = None
        longitude: Optional[float] = None
        place: Optional[str] = Field(default=None, max_length=120)

        @field_validator("place")
        @classmethod
        def _clean_place(cls, v: Optional[str]) -> Optional[str]:
            if v is None:
                return None
            cleaned = re.sub(r"[\x00-\x1f\x7f]", "", v).strip()
            return cleaned or None

    class SetAlarmRequest(BaseModel):
        reset: bool = False
        hour: Optional[int] = Field(default=None, ge=0, le=23)
        minute: int = Field(default=0, ge=0, le=59)

    class SnoozeAlarmRequest(BaseModel):
        minutes: int = Field(default=10, ge=1, le=120)

else:

    @dataclass
    class ChatRequest:
        message: str

        def __post_init__(self):
            if not isinstance(self.message, str) or not self.message.strip():
                raise SchemaValidationError("Empty message")
            cleaned = self.message.strip()
            if len(cleaned) > 1000:
                raise SchemaValidationError("Message exceeds 1000 character limit")
            self.message = cleaned

    @dataclass
    class SpeakRequest:
        text: str

        def __post_init__(self):
            if not isinstance(self.text, str) or not self.text.strip():
                raise SchemaValidationError("Empty text")
            cleaned = self.text.strip()
            if len(cleaned) > 1000:
                raise SchemaValidationError("Text exceeds 1000 character limit")
            self.text = cleaned

    @dataclass
    class LocationRequest:
        latitude: Optional[float] = None
        longitude: Optional[float] = None
        place: Optional[str] = None

        def __post_init__(self):
            if self.latitude is not None or self.longitude is not None:
                if self.latitude is None or self.longitude is None:
                    raise SchemaValidationError("Both latitude and longitude are required")
                self.latitude, self.longitude = validate_coordinates(self.latitude, self.longitude)
            if self.place is not None:
                if not isinstance(self.place, str):
                    raise SchemaValidationError("Place must be a string")
                cleaned = re.sub(r"[\x00-\x1f\x7f]", "", self.place).strip()[:120]
                self.place = cleaned or None
            if self.latitude is None and not self.place:
                raise SchemaValidationError("Provide either {latitude, longitude} or {place}")

    @dataclass
    class SetAlarmRequest:
        reset: bool = False
        hour: Optional[int] = None
        minute: int = 0

        def __post_init__(self):
            self.reset = bool(self.reset)
            if not self.reset:
                if self.hour is None or isinstance(self.hour, bool) or isinstance(self.minute, bool):
                    raise SchemaValidationError("Invalid hour or minute")
                try:
                    self.hour = int(self.hour)
                    self.minute = int(self.minute)
                except (TypeError, ValueError) as exc:
                    raise SchemaValidationError("Hour and minute must be integers") from exc
                if not (0 <= self.hour <= 23 and 0 <= self.minute <= 59):
                    raise SchemaValidationError("Time out of range (hour 0-23, minute 0-59)")

    @dataclass
    class SnoozeAlarmRequest:
        minutes: int = 10

        def __post_init__(self):
            if isinstance(self.minutes, bool):
                raise SchemaValidationError("Minutes must be an integer")
            try:
                self.minutes = int(self.minutes)
            except (TypeError, ValueError) as exc:
                raise SchemaValidationError("Minutes must be an integer") from exc
            if not (1 <= self.minutes <= 120):
                raise SchemaValidationError("Snooze minutes must be between 1 and 120")


def validate_payload(schema_cls, data: dict):
    """Validates a dictionary payload against the given schema class."""
    if not isinstance(data, dict):
        raise SchemaValidationError("JSON body must be an object.")
    try:
        if HAS_PYDANTIC:
            obj = schema_cls(**data)
            if schema_cls is LocationRequest:
                if obj.latitude is not None or obj.longitude is not None:
                    if obj.latitude is None or obj.longitude is None:
                        raise SchemaValidationError("Both latitude and longitude are required.")
                    obj.latitude, obj.longitude = validate_coordinates(obj.latitude, obj.longitude)
                elif not obj.place:
                    raise SchemaValidationError("Provide either {latitude, longitude} or {place}.")
            elif schema_cls is SetAlarmRequest and not obj.reset and obj.hour is None:
                raise SchemaValidationError("Hour is required when reset is false.")
            return obj

        if schema_cls is ChatRequest:
            return ChatRequest(message=data.get("message", ""))
        if schema_cls is SpeakRequest:
            return SpeakRequest(text=data.get("text", ""))
        if schema_cls is LocationRequest:
            return LocationRequest(
                latitude=data.get("latitude"),
                longitude=data.get("longitude"),
                place=data.get("place") if data.get("place") is not None else data.get("location"),
            )
        if schema_cls is SetAlarmRequest:
            return SetAlarmRequest(
                reset=bool(data.get("reset", False)),
                hour=data.get("hour"),
                minute=data.get("minute", 0) if data.get("minute") is not None else 0,
            )
        if schema_cls is SnoozeAlarmRequest:
            return SnoozeAlarmRequest(
                minutes=data.get("minutes", 10) if data.get("minutes") is not None else 10
            )
        return schema_cls(**data)
    except PydanticValidationError as exc:
        raise SchemaValidationError(str(exc)) from exc
