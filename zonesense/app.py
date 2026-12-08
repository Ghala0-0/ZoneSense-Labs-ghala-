"""ZoneSense Application Factory — Layered Modular Monolith composition root (Lab 5)."""

from __future__ import annotations

import hashlib
import mimetypes
import os
import secrets
import tempfile
from datetime import timedelta
from pathlib import Path

from dotenv import load_dotenv
from flask import Flask

from zonesense.application.alert_manager import AlertManager
from zonesense.application.approval_service import ApprovalService
from zonesense.application.audit_logger import AuditLogger
from zonesense.application.control_proposal_service import ControlProposalService
from zonesense.application.digital_twin_service import DigitalTwinEnergyService
from zonesense.application.maintenance_history_service import MaintenanceHistoryService
from zonesense.application.monitoring_service import MonitoringService
from zonesense.application.sensor_ingestion_service import SensorIngestionService
from zonesense.application.sensor_simulator import SimulatedSensorGateway
from zonesense.data.database import Database
from zonesense.data.repository import ZoneSenseRepository
from zonesense.domain.hvac_adapter import (
    HVACController,
    SimulatedHVACAdapter,
    VendorHVACAdapter,
    VendorHVACApi,
)
from zonesense.domain.models import UserRole
from zonesense.presentation.api import api_bp, web_bp
from zonesense.presentation.auth import hash_password

DEFAULT_ZONES = [
    ("Z01", "Main Lobby & Reception", "Ground Floor", 4.2),
    ("Z02", "Computer Science Lab 201", "Floor 2", 5.5),
    ("Z03", "Library Reading Hall", "Floor 1", 3.8),
    ("Z04", "Lecture Theater A", "Floor 2", 6.4),
    ("Z05", "Student Collaboration Commons", "Floor 1", 3.2),
    ("Z06", "Server & Control Room", "Basement", 4.8),
]

TECHNICIAN_ZONES = [
    ("E01", "Robotics & Mechatronics Bay", "Ground Floor", 6.2),
    ("E02", "Cleanroom Instrumentation Lab", "Floor 2", 7.1),
    ("E03", "Thermal Systems Workshop", "Basement", 5.8),
    ("E04", "Mechanical Plant & Chiller Room", "Basement", 8.4),
    ("E05", "Graduate Research Studio", "Floor 3", 3.6),
    ("E06", "Fabrication & 3D Print Studio", "Floor 1", 4.9),
]


def _seed_defaults(repo: ZoneSenseRepository) -> None:
    repo.ensure_building("BLDG-01", "Effat Smart Academic Building")
    repo.ensure_building("BLDG-02", "Effat Engineering & Research Annex")

    # Seed default users with salted PBKDF2-SHA256 hashes (0 plaintext passwords — NFR13)
    repo.create_user(
        user_id="USR-RES-01",
        username="resident",
        full_name="Building Resident",
        password_hash=hash_password("resident123"),
        role=UserRole.BUILDING_RESIDENT.value,
        building_id="BLDG-01",
    )
    repo.create_user(
        user_id="USR-TECH-01",
        username="technician",
        full_name="HVAC Maintenance Technician",
        password_hash=hash_password("tech123"),
        role=UserRole.HVAC_TECHNICIAN.value,
        building_id="BLDG-02",
    )

    if repo.count_zones("BLDG-01") == 0:
        for zid, name, floor, rated_kw in DEFAULT_ZONES:
            repo.create_zone(
                zone_id=zid,
                name=name,
                floor=floor,
                building_id="BLDG-01",
                rated_power_kw=rated_kw,
            )

    if repo.count_zones("BLDG-02") == 0:
        for zid, name, floor, rated_kw in TECHNICIAN_ZONES:
            repo.create_zone(
                zone_id=zid,
                name=name,
                floor=floor,
                building_id="BLDG-02",
                rated_power_kw=rated_kw,
            )


def _seed_initial_maintenance(
    repo: ZoneSenseRepository,
    maintenance_service: MaintenanceHistoryService,
) -> None:
    """Seed distinct initial maintenance records for each building so Maintenance views are populated."""
    if not repo.list_maintenance_records(building_id="BLDG-01"):
        z04_alerts = repo.list_alerts(zone_id="Z04", limit=1)
        if z04_alerts:
            maintenance_service.record_maintenance(
                alert_id=z04_alerts[0].alert_id,
                technician_id="USR-TECH-01",
                work_performed="Inspected Lecture Theater A chilled-water valve actuator and balanced supply diffuser.",
                status="in_progress",
                resolved=False,
            )

    if not repo.list_maintenance_records(building_id="BLDG-02"):
        e01_alerts = repo.list_alerts(zone_id="E01", limit=1)
        if e01_alerts:
            maintenance_service.record_maintenance(
                alert_id=e01_alerts[0].alert_id,
                technician_id="USR-TECH-01",
                work_performed="Diagnostic pressure test on Robotics Bay AHU-3 condenser coil; awaiting secondary damper part.",
                status="in_progress",
                resolved=False,
            )
        e03_alerts = repo.list_alerts(zone_id="E03", limit=1)
        if e03_alerts:
            maintenance_service.record_maintenance(
                alert_id=e03_alerts[0].alert_id,
                technician_id="USR-TECH-01",
                work_performed="Replaced clogged MERV-13 intake pre-filter and recalibrated Thermal Workshop CO2 sensor.",
                status="completed",
                resolved=True,
            )


def create_app(test_config: dict[str, object] | None = None) -> Flask:
    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    # Some Windows Python installations lack the WebP MIME mapping.
    mimetypes.add_type("image/webp", ".webp")

    app = Flask(
        __name__,
        template_folder="presentation/templates",
        static_folder="presentation/static",
    )

    is_vercel = os.getenv("VERCEL") == "1"
    vercel_db_path = (Path(tempfile.gettempdir()) / "zonesense.db").as_posix()
    default_db_url = (
        f"sqlite:///{vercel_db_path}" if is_vercel else "sqlite:///zonesense.db"
    )
    default_sim = "0" if is_vercel else "1"

    secret_key = os.getenv("ZONESENSE_SECRET_KEY")
    if not secret_key:
        if is_vercel:
            # Serverless instances must share a signing key across cold starts when
            # ZONESENSE_SECRET_KEY is not configured in Vercel environment variables.
            seed = "|".join(
                [
                    os.getenv("VERCEL_PROJECT_ID", "zonesense"),
                    os.getenv("VERCEL_GIT_COMMIT_SHA", ""),
                    os.getenv("VERCEL_ENV", "production"),
                ]
            )
            secret_key = hashlib.sha256(seed.encode("utf-8")).hexdigest()
        else:
            secret_key = secrets.token_hex(32)

    app.config["SECRET_KEY"] = secret_key
    app.config["DATABASE_URL"] = os.getenv("DATABASE_URL") or default_db_url
    app.config["SENSOR_GATEWAY_KEY"] = os.getenv("SENSOR_GATEWAY_KEY", "")
    app.config["HVAC_ADAPTER_MODE"] = os.getenv("HVAC_ADAPTER_MODE", "simulated")
    app.config["ENABLE_SIMULATOR"] = os.getenv("ENABLE_SIMULATOR", default_sim) == "1"
    app.config["SIMULATOR_INTERVAL_SECONDS"] = int(
        os.getenv("SIMULATOR_INTERVAL_SECONDS", "15")
    )
    app.config["SEED_INITIAL_DATA"] = os.getenv("SEED_INITIAL_DATA", "1") == "1"
    app.config["SESSION_COOKIE_HTTPONLY"] = True
    app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
    app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(hours=12)

    if test_config:
        app.config.update(test_config)

    # Layer 4: Data & Integration
    db = Database(str(app.config["DATABASE_URL"]))
    db.create_tables()
    repo = ZoneSenseRepository(db)

    # Layer 3 + 2: Domain Rules, Observer Subject & Application Services
    alert_manager = AlertManager(repo)
    audit_logger = AuditLogger(repo)
    proposal_service = ControlProposalService(repo)

    # Wire Observer Pattern subscriptions (Lab 5 Pattern 2)
    alert_manager.subscribe(proposal_service)
    alert_manager.subscribe(audit_logger)

    monitoring_service = MonitoringService(repo, alert_manager)
    ingestion_service = SensorIngestionService(repo, monitoring_service, audit_logger)

    adapter_mode = str(app.config["HVAC_ADAPTER_MODE"]).lower()
    hvac_controller: HVACController = (
        VendorHVACAdapter(VendorHVACApi())
        if adapter_mode == "vendor"
        else SimulatedHVACAdapter()
    )
    approval_service = ApprovalService(repo, hvac_controller, audit_logger)
    maintenance_history_service = MaintenanceHistoryService(repo, audit_logger)
    digital_twin_service = DigitalTwinEnergyService(repo, monitoring_service, audit_logger)
    simulator = SimulatedSensorGateway(
        repo,
        ingestion_service,
        interval_seconds=int(app.config["SIMULATOR_INTERVAL_SECONDS"]),
    )

    app.extensions["zonesense"] = {
        "db": db,
        "repo": repo,
        "alert_manager": alert_manager,
        "audit_logger": audit_logger,
        "proposal_service": proposal_service,
        "monitoring_service": monitoring_service,
        "ingestion_service": ingestion_service,
        "approval_service": approval_service,
        "maintenance_history_service": maintenance_history_service,
        "digital_twin_service": digital_twin_service,
        "simulator": simulator,
    }

    if app.config.get("SEED_INITIAL_DATA", True):
        _seed_defaults(repo)
        digital_twin_service.seed_initial_energy_metrics()
        simulator.seed_initial_readings()
        _seed_initial_maintenance(repo, maintenance_history_service)

    if app.config.get("ENABLE_SIMULATOR", False):
        simulator.start_background()

    # Layer 1: Presentation
    app.register_blueprint(web_bp)
    app.register_blueprint(api_bp)

    @app.after_request
    def add_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers["Cache-Control"] = "no-store"
        return response

    return app
