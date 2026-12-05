import uuid
from datetime import datetime, timezone
from sqlalchemy import Column, String, Boolean, DateTime, ForeignKey, JSON
from app.core.database import Base


class CameraCalibration(Base):
    """Stores 4-point homography calibration & Vision-Twin stream state per facility floor."""

    __tablename__ = "camera_calibrations"

    id = Column(String, primary_key=True, index=True, default=lambda: str(uuid.uuid4()))
    facility_id = Column(
        String,
        ForeignKey("facilities.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    floor_id = Column(
        String,
        ForeignKey("floors.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )
    stream_url = Column(String, nullable=False, default="0")
    cam_points_json = Column(JSON, nullable=False)
    twin_points_json = Column(JSON, nullable=False)
    homography_matrix_json = Column(JSON, nullable=False)
    is_active = Column(Boolean, nullable=False, default=False)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )
