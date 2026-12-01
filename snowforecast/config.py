"""Load riding areas and model settings from config/areas.toml."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_PATH = Path(os.environ.get("SNOW_CONFIG", ROOT / "config" / "areas.toml"))


DEFAULT_AVALANCHE_ADVICE = ("Check the Avalanche Canada forecast at avalanche.ca before riding "
                            "and carry beacon, shovel and probe.")


@dataclass(frozen=True)
class Area:
    id: str
    name: str
    spot: str
    lat: float
    lon: float
    elevation_m: float
    timezone: str
    province: str
    nws_point: tuple[float, float] | None = None
    pillow_station: str | None = None
    avalanche_advice: str = DEFAULT_AVALANCHE_ADVICE
    parent: str | None = None  # riding spot inside a larger area (e.g. Frisby Ridge in Revelstoke)


@dataclass(frozen=True)
class Model:
    id: str
    label: str
    weight: float
    max_days: int


@dataclass(frozen=True)
class Config:
    areas: dict[str, Area]
    models: dict[str, Model] = field(default_factory=dict)


def load_config(path: Path | str = CONFIG_PATH) -> Config:
    with open(path, "rb") as fh:
        raw = tomllib.load(fh)
    areas = {}
    for area_id, a in raw.get("areas", {}).items():
        nws = a.get("nws_point")
        areas[area_id] = Area(
            id=area_id,
            name=a["name"],
            spot=a.get("spot", a["name"]),
            lat=float(a["lat"]),
            lon=float(a["lon"]),
            elevation_m=float(a["elevation_m"]),
            timezone=a.get("timezone", "America/Vancouver"),
            province=a.get("province", "BC"),
            nws_point=(float(nws[0]), float(nws[1])) if nws else None,
            pillow_station=a.get("pillow_station"),
            avalanche_advice=a.get("avalanche_advice", DEFAULT_AVALANCHE_ADVICE),
            parent=a.get("parent"),
        )
    models = {
        model_id: Model(
            id=model_id,
            label=m.get("label", model_id),
            weight=float(m.get("weight", 1.0)),
            max_days=int(m.get("max_days", 16)),
        )
        for model_id, m in raw.get("models", {}).items()
    }
    for area in areas.values():
        if area.parent and area.parent not in areas:
            raise ValueError(f"area {area.id!r} has unknown parent {area.parent!r}")
    return Config(areas=areas, models=models)


def children(cfg: Config, area_id: str) -> list[Area]:
    """Riding spots whose forecasts are pooled into this area's blend."""
    return [a for a in cfg.areas.values() if a.parent == area_id]
