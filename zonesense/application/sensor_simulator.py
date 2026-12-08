"""Simulated Environmental Sensors external system for prototype operation (Lab 1 & Lab 5)."""

from __future__ import annotations

import logging
import random
import threading
from datetime import datetime, timezone

from zonesense.application.sensor_ingestion_service import SensorIngestionService
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.models import (
    MISSED_INTERVALS_FOR_UNAVAILABLE,
    REPORTING_INTERVAL_SECONDS,
    MeasurementType,
    SensorAvailability,
    utc_now,
)

logger = logging.getLogger(__name__)


class SimulatedSensorGateway:
    """
    Simulates periodic environmental sensor readings (<= 60s per FR2) across configured zones.
    Respects sensors manually paused to demonstrate NFR3 (unavailable after 3 missed intervals).
    """

    NORMAL_RANGES: dict[MeasurementType, tuple[float, float]] = {
        MeasurementType.TEMPERATURE: (21.2, 24.4),
        MeasurementType.CO2: (460.0, 740.0),
        MeasurementType.HUMIDITY: (38.0, 52.0),
        MeasurementType.SOUND_LEVEL: (38.0, 58.0),
    }

    LIVE_JITTER: dict[MeasurementType, float] = {
        MeasurementType.TEMPERATURE: 0.15,
        MeasurementType.CO2: 8.0,
        MeasurementType.HUMIDITY: 0.4,
        MeasurementType.SOUND_LEVEL: 0.8,
    }

    # Distinct, realistic baseline telemetry per zone across both accounts' buildings
    SEED_PROFILES: dict[str, dict[MeasurementType, float]] = {
        # BLDG-01: Effat Smart Academic Building (Building Resident)
        "Z01": {
            MeasurementType.TEMPERATURE: 22.4,
            MeasurementType.CO2: 540.0,
            MeasurementType.HUMIDITY: 44.0,
            MeasurementType.SOUND_LEVEL: 47.2,
        },
        "Z02": {
            MeasurementType.TEMPERATURE: 25.1,
            MeasurementType.CO2: 1620.0,  # Critical -> triggers controllable HVAC proposal
            MeasurementType.HUMIDITY: 48.2,
            MeasurementType.SOUND_LEVEL: 54.5,
        },
        "Z03": {
            MeasurementType.TEMPERATURE: 21.8,
            MeasurementType.CO2: 485.0,
            MeasurementType.HUMIDITY: 43.1,
            MeasurementType.SOUND_LEVEL: 36.4,
        },
        "Z04": {
            MeasurementType.TEMPERATURE: 27.6,  # Warning -> triggers controllable HVAC proposal
            MeasurementType.CO2: 820.0,
            MeasurementType.HUMIDITY: 51.4,
            MeasurementType.SOUND_LEVEL: 59.0,
        },
        "Z05": {
            MeasurementType.TEMPERATURE: 23.2,
            MeasurementType.CO2: 690.0,
            MeasurementType.HUMIDITY: 46.5,
            MeasurementType.SOUND_LEVEL: 76.5,  # Warning -> non-HVAC acoustic alert
        },
        "Z06": {
            MeasurementType.TEMPERATURE: 21.0,
            MeasurementType.CO2: 420.0,
            MeasurementType.HUMIDITY: 41.0,
            MeasurementType.SOUND_LEVEL: 52.1,
        },
        # BLDG-02: Effat Engineering & Research Annex (HVAC Technician)
        "E01": {
            MeasurementType.TEMPERATURE: 30.8,  # Critical -> triggers cooling proposal
            MeasurementType.CO2: 910.0,
            MeasurementType.HUMIDITY: 55.6,
            MeasurementType.SOUND_LEVEL: 66.2,
        },
        "E02": {
            MeasurementType.TEMPERATURE: 24.1,
            MeasurementType.CO2: 515.0,
            MeasurementType.HUMIDITY: 78.5,  # Critical -> triggers dehumidifier proposal
            MeasurementType.SOUND_LEVEL: 48.8,
        },
        "E03": {
            MeasurementType.TEMPERATURE: 26.2,
            MeasurementType.CO2: 1185.0,  # Warning -> triggers ventilation proposal
            MeasurementType.HUMIDITY: 52.0,
            MeasurementType.SOUND_LEVEL: 63.5,
        },
        "E04": {
            MeasurementType.TEMPERATURE: 25.2,
            MeasurementType.CO2: 610.0,
            MeasurementType.HUMIDITY: 47.5,
            MeasurementType.SOUND_LEVEL: 81.2,  # Warning -> acoustic inspection alert
        },
        "E05": {
            MeasurementType.TEMPERATURE: 22.1,
            MeasurementType.CO2: 505.0,
            MeasurementType.HUMIDITY: 44.8,
            MeasurementType.SOUND_LEVEL: 40.6,
        },
        "E06": {
            MeasurementType.TEMPERATURE: 23.5,
            MeasurementType.CO2: 655.0,
            MeasurementType.HUMIDITY: 42.2,
            MeasurementType.SOUND_LEVEL: 54.0,
        },
    }

    def __init__(
        self,
        repo: ZoneSenseRepository,
        ingestion_service: SensorIngestionService,
        interval_seconds: int = 15,
    ) -> None:
        self._repo = repo
        self._ingestion = ingestion_service
        self._interval = max(5, min(60, interval_seconds))
        self._paused_sensors: set[tuple[str, MeasurementType]] = set()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def pause_sensor(self, zone_id: str, sensor_type: MeasurementType) -> None:
        self._paused_sensors.add((zone_id.upper(), sensor_type))

    def resume_sensor(self, zone_id: str, sensor_type: MeasurementType) -> None:
        self._paused_sensors.discard((zone_id.upper(), sensor_type))

    def emit_normal_tick(self, now: datetime | None = None) -> int:
        """Emit one fresh normal reading for every non-paused sensor across all zones."""
        ts = now or utc_now()
        count = 0
        for zone in self._repo.list_zones():
            for mtype in MeasurementType:
                if (zone.zone_id, mtype) in self._paused_sensors:
                    continue
                low, high = self.NORMAL_RANGES[mtype]
                value = round(random.uniform(low, high), 1)
                try:
                    self._ingestion.ingest_reading(
                        zone_id=zone.zone_id,
                        sensor_type=mtype.value,
                        value=value,
                        timestamp=ts,
                    )
                    count += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Simulator failed reading for %s/%s: %s",
                        zone.zone_id,
                        mtype.value,
                        exc,
                    )
        self._ingestion.check_sensor_availability(now=ts)
        return count

    def emit_live_tick(self, now: datetime | None = None) -> int:
        """Keep all non-paused sensors fresh with gentle realistic jitter around their active baseline."""
        ts = now or utc_now()
        count = 0
        for zone in self._repo.list_zones():
            sensors_by_type = {s.sensor_type: s for s in zone.sensors}
            profile = self.SEED_PROFILES.get(zone.zone_id, {})
            for mtype in MeasurementType:
                if (zone.zone_id, mtype) in self._paused_sensors:
                    continue
                sensor = sensors_by_type.get(mtype.value)
                base_val = (
                    sensor.last_value
                    if sensor is not None and sensor.last_value is not None
                    else profile.get(mtype)
                )
                if base_val is None:
                    low, high = self.NORMAL_RANGES[mtype]
                    base_val = (low + high) / 2.0
                jitter = self.LIVE_JITTER[mtype]
                value = round(max(0.0, base_val + random.uniform(-jitter, jitter)), 1)
                try:
                    self._ingestion.ingest_reading(
                        zone_id=zone.zone_id,
                        sensor_type=mtype.value,
                        value=value,
                        timestamp=ts,
                    )
                    count += 1
                except Exception as exc:  # noqa: BLE001
                    logger.warning(
                        "Simulator live tick failed for %s/%s: %s",
                        zone.zone_id,
                        mtype.value,
                        exc,
                    )
        self._ingestion.check_sensor_availability(now=ts)
        return count

    def _is_sensor_fresh(self, last_reading_at: datetime | None, now: datetime) -> bool:
        if last_reading_at is None:
            return False
        ts = (
            last_reading_at
            if last_reading_at.tzinfo
            else last_reading_at.replace(tzinfo=timezone.utc)
        )
        stale_cutoff = REPORTING_INTERVAL_SECONDS * MISSED_INTERVALS_FOR_UNAVAILABLE
        return (now - ts).total_seconds() < stale_cutoff

    def seed_initial_readings(self) -> None:
        """Populate realistic initial readings on startup and refresh stale/unavailable sensors."""
        ts = utc_now()
        for zone in self._repo.list_zones():
            # Skip only if ALL sensors are currently available AND fresh (< 180s old)
            if zone.sensors and all(
                s.availability_status == SensorAvailability.AVAILABLE.value
                and s.last_value is not None
                and self._is_sensor_fresh(s.last_reading_at, ts)
                for s in zone.sensors
            ):
                continue
            profile = self.SEED_PROFILES.get(zone.zone_id, {})
            for mtype in MeasurementType:
                if mtype in profile:
                    val = profile[mtype]
                else:
                    low, high = self.NORMAL_RANGES[mtype]
                    val = round(random.uniform(low, high), 1)
                self._ingestion.ingest_reading(
                    zone_id=zone.zone_id,
                    sensor_type=mtype.value,
                    value=val,
                    timestamp=ts,
                )

    def start_background(self) -> None:
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_event.clear()

        def _loop() -> None:
            while not self._stop_event.wait(self._interval):
                try:
                    self.emit_live_tick()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("Background simulator tick error: %s", exc)

        self._thread = threading.Thread(target=_loop, name="ZoneSense-Simulator", daemon=True)
        self._thread.start()

    def stop_background(self) -> None:
        self._stop_event.set()
