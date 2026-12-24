"""Course materials: files and links for one class (term, faculty, semester, subject).

Created by alembic revision ``g20261231_course_materials``; keep the model in sync with it.
Written by ``app.services.materials`` only (docs/system/domain-rules.md §11).
"""
from sqlalchemy import BigInteger, CheckConstraint, Column, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.sql import func

from app.core.database import Base


class CourseMaterial(Base):
    __tablename__ = "course_materials"

    id = Column(Integer, primary_key=True)
    term_id = Column(Integer, ForeignKey("semester_configurations.id", ondelete="RESTRICT"), nullable=False)
    faculty_id = Column(Integer, ForeignKey("faculties.id", ondelete="RESTRICT"), nullable=False)
    semester = Column(Integer, nullable=False)
    subject_id = Column(Integer, ForeignKey("subjects.id", ondelete="RESTRICT"), nullable=False)
    title = Column(String(200), nullable=False)
    description = Column(Text, nullable=True)
    url = Column(Text, nullable=True)  # a link…
    file_name = Column(String(255), nullable=True)  # …or a file: the name it had when it was uploaded
    stored_name = Column(String(64), nullable=True)  # its random name in UPLOAD_DIR/materials
    size_bytes = Column(BigInteger, nullable=True)
    created_by = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())

    __table_args__ = (
        CheckConstraint("num_nonnulls(url, stored_name) = 1", name="ck_material_link_or_file"),
        CheckConstraint("num_nonnulls(file_name, stored_name, size_bytes) IN (0, 3)", name="ck_material_file"),
        Index("ix_course_materials_class", "term_id", "faculty_id", "semester", "subject_id"),
        Index("ix_course_materials_subject", "subject_id"),
    )
