from pydantic import AfterValidator, BaseModel, EmailStr, Field, field_validator
from typing import Annotated, Optional, List, Dict, Any, Union
from app.core.permissions import ALL_PERMISSIONS
from datetime import datetime
from enum import Enum

# Enums

class UserRole(str, Enum):
    ADMIN = "admin"
    STUDENT = "student"
    # Align with DB enum which stores teacher role as 'faculty'
    TEACHER = "faculty"
    FACULTY = "faculty"  # alias for clarity/compatibility
    GUARDIAN = "guardian"

class AttendanceStatus(str, Enum):
    PRESENT = "present"
    ABSENT = "absent"
    LATE = "late"

# New Enums for method and priority
class AttendanceMethod(str, Enum):
    MANUAL = "manual"
    FACE = "face"
    OTHER = "other"

class InsightPriority(str, Enum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"

class ExamType(str, Enum):
    MIDTERM = "midterm"
    FINAL = "final"
    QUIZ = "quiz"
    ASSIGNMENT = "assignment"

class NotificationType(str, Enum):
    INFO = "info"
    WARNING = "warning"
    SUCCESS = "success"
    DANGER = "danger"

# Base schemas
class UserBase(BaseModel):
    email: EmailStr
    full_name: str
    role: UserRole = UserRole.STUDENT

class UserCreate(UserBase):
    #: Leave it out: the person then chooses their own with the link in the response.
    password: Optional[str] = Field(None, min_length=8)

class SetupLinkFields(BaseModel):
    """Only in the answer to creating an account without a password; can't be read again."""
    setup_url: Optional[str] = None
    link_expires_at: Optional[datetime] = None

class UserUpdate(BaseModel):
    email: Optional[EmailStr] = None
    full_name: Optional[str] = None
    is_active: Optional[bool] = None

class User(UserBase):
    id: int
    is_active: bool
    permissions: Optional[List[str]] = None  # the signed-in admin's own; null for other roles and in lists
    created_at: datetime
    updated_at: datetime
    
    class Config:
        from_attributes = True

# Adding people from a CSV file
class CsvFile(BaseModel):
    csv: str = Field(min_length=1, max_length=3_000_000)

class CsvImport(CsvFile):
    expected: int = Field(ge=0)  # the number of new people the admin saw when checking the file

# Student schemas
class StudentBase(BaseModel):
    student_id: Optional[str] = None  # Make optional - will be auto-generated if not provided
    faculty_id: int  # Make faculty_id required
    semester: int = 1  # Current semester (1-8)
    year: int = 1  # Current academic year (1-4)
    batch: int  # Year when student joined (e.g., 2025)
    phone_number: Optional[str] = None
    emergency_contact: Optional[str] = None

class StudentCreate(StudentBase):
    user: UserCreate
    photo: Optional[str] = None  # base64 picture; POST /students/ requires it (422 photo_required)

class StudentUpdate(BaseModel):
    faculty_id: Optional[int] = None  # Changed to faculty_id
    semester: Optional[int] = None
    year: Optional[int] = None
    batch: Optional[int] = None
    phone_number: Optional[str] = None
    emergency_contact: Optional[str] = None
    face_encoding: Optional[List[float]] = None
    profile_image_url: Optional[str] = None

class Student(StudentBase):
    id: int
    user_id: int
    profile_image_url: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    user: User
    
    class Config:
        from_attributes = True

# Admin schemas
def _known_permissions(value: Optional[List[str]]) -> Optional[List[str]]:
    unknown = sorted(set(value or ()) - set(ALL_PERMISSIONS))
    if unknown:
        raise ValueError(f"Unknown permissions: {', '.join(unknown)}")
    return None if value is None else [p for p in ALL_PERMISSIONS if p in value]


PermissionList = Annotated[Optional[List[str]], AfterValidator(_known_permissions)]


class AdminBase(BaseModel):
    admin_id: str
    name: str
    department: Optional[str] = None
    permissions: List[str] = []

class AdminCreate(BaseModel):
    admin_id: Optional[str] = None  # generated when omitted
    name: str = Field(..., min_length=1, max_length=255)
    department: Optional[str] = None
    permissions: PermissionList = None
    user: UserCreate

class AdminUpdate(BaseModel):
    """Only the fields that are sent change."""
    admin_id: Optional[str] = None
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    department: Optional[str] = None
    permissions: PermissionList = None
    is_active: Optional[bool] = None

class Admin(AdminBase):
    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime
    user: User
    
    class Config:
        from_attributes = True

class AdminCreated(Admin, SetupLinkFields):
    pass

# Teacher schemas
class TeacherBase(BaseModel):
    # Optional on input; server will auto-generate when creating
    teacher_id: Optional[str] = None
    name: str
    faculty_id: Optional[int] = None
    department: Optional[str] = None
    phone_number: Optional[str] = None
    office_location: Optional[str] = None

class TeacherCreate(TeacherBase):
    user: UserCreate

class TeacherUpdate(BaseModel):
    # Display name; also written to users.full_name (the name shown everywhere).
    name: Optional[str] = Field(None, min_length=1, max_length=255)
    faculty_id: Optional[int] = None
    department: Optional[str] = None
    phone_number: Optional[str] = None
    office_location: Optional[str] = None

class TeacherSelfUpdate(BaseModel):
    """What teachers may change about themselves. Name, faculty and department are admin-only."""
    phone_number: Optional[str] = None
    office_location: Optional[str] = None

class Teacher(TeacherBase):
    # In responses, teacher_id is always present
    teacher_id: str
    id: int
    user_id: int
    created_at: datetime
    updated_at: datetime
    user: User
    
    class Config:
        from_attributes = True

class TeacherPage(BaseModel):
    total: int
    items: List[Teacher]

class TeacherCreated(Teacher, SetupLinkFields):
    pass

# Teacher Assignment schemas
class TeacherAssignmentResponse(BaseModel):
    """Response model for teacher's subject assignments"""
    id: int  # ClassSchedule ID
    subject_id: int
    subject_name: str
    subject_code: str
    faculty_id: int
    faculty_name: str
    semester: int
    day_of_week: str
    start_time: str
    end_time: str
    classroom: Optional[str]
    academic_year: int
    student_count: Optional[int] = 0
    time_slot_display: str
    
    class Config:
        from_attributes = True

class TeacherAssignmentCreate(BaseModel):
    """Create a teacher assignment by assigning them to a ClassSchedule"""
    schedule_id: int  # Existing ClassSchedule ID

# Subject schemas
class SubjectBase(BaseModel):
    name: str
    code: str
    description: Optional[str] = None
    credits: int = 3
    class_schedule: Optional[Dict[str, Any]] = None
    faculty_id: Optional[int] = None

class SubjectCreate(SubjectBase):
    pass

class Subject(SubjectBase):
    id: int
    created_at: datetime
    faculty_id: Optional[int] = None
    
    class Config:
        from_attributes = True

# Attendance schemas
class AttendanceRecordBase(BaseModel):
    date: datetime
    status: AttendanceStatus
    method: AttendanceMethod = AttendanceMethod.MANUAL
    confidence_score: Optional[float] = None
    marked_by: str = "face_recognition"
    notes: Optional[str] = None
    period: Optional[int] = None  # Period number for tracking multiple classes per day
    time_slot: Optional[str] = None  # Time slot string like "09:00-10:00"

class AttendanceRecordCreate(AttendanceRecordBase):
    student_id: int
    subject_id: int

class AttendanceRecord(AttendanceRecordBase):
    """Read model for attendance_records rows (GET /face-recognition/my-attendance).

    Every legal row must serialise: the auto-absent finalizer writes ``marked_by`` NULL,
    ``marked_by`` is otherwise a users.id (returned as a string, as before), and the DB status
    enum also holds ``excused`` / legacy ``cancelled``.
    """
    id: int
    student_id: int
    subject_id: int
    status: str
    marked_by: Optional[str] = None
    created_at: datetime
    student: Student
    subject: Subject

    @field_validator("status", mode="before")
    @classmethod
    def _status_value(cls, v):
        return getattr(v, "value", v)

    @field_validator("marked_by", mode="before")
    @classmethod
    def _marked_by_str(cls, v):
        return None if v is None else str(v)

    class Config:
        from_attributes = True

# Mark schemas
class MarkBase(BaseModel):
    exam_type: ExamType
    marks_obtained: float
    total_marks: float
    grade: Optional[str] = None
    exam_date: datetime

class MarkCreate(MarkBase):
    student_id: int
    subject_id: int

class Mark(MarkBase):
    id: int
    student_id: int
    subject_id: int
    created_at: datetime
    student: Student
    subject: Subject
    
    class Config:
        from_attributes = True

# Face Recognition schemas
class FaceRecognitionResponse(BaseModel):
    success: bool
    student_id: Optional[int] = None
    confidence_score: Optional[float] = None
    message: str
    attendance_marked: bool = False

# Authentication schemas
class Token(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: User

class LoginRequest(BaseModel):
    email: EmailStr
    password: str

# Password Reset schemas
class PasswordResetRequest(BaseModel):
    email: EmailStr

class PasswordChangeRequest(BaseModel):
    current_password: str = Field(..., max_length=200)
    new_password: str = Field(..., min_length=8, max_length=200)

class PasswordResetConfirm(BaseModel):
    token: str
    new_password: str = Field(..., min_length=8)

class PasswordResetResponse(BaseModel):
    success: bool
    message: str
    reset_token: Optional[str] = None
    reset_url: Optional[str] = None
    delivery: Optional[str] = None  # forgot-password: "email" (a link is sent) or "admin" (an admin makes one)

# Dashboard schemas
class AttendanceStats(BaseModel):
    total_classes: int
    present_days: int
    absent_days: int
    late_days: int
    attendance_percentage: float

class StudentDashboard(BaseModel):
    student: Student
    attendance_stats: AttendanceStats
    recent_attendance: List[AttendanceRecord]
    upcoming_exams: List[Dict[str, Any]]
    ai_insights: List[Dict[str, Any]]

class AIInsightBase(BaseModel):
    insight_type: str
    title: str
    description: str
    data: Optional[Dict[str, Any]] = None
    confidence: Optional[float] = None
    priority: InsightPriority = InsightPriority.MEDIUM

class AIInsight(AIInsightBase):
    id: int
    student_id: int
    is_active: bool
    created_at: datetime
    expires_at: Optional[datetime] = None
    
    class Config:
        from_attributes = True

# Faculty schemas
class FacultyBase(BaseModel):
    name: str
    code: Optional[str] = None
    description: Optional[str] = None

class FacultyCreate(BaseModel):
    name: str
    code: str  # Required for creation
    description: Optional[str] = None

class FacultyUpdate(BaseModel):
    duration_semesters: int = Field(ge=1, le=8)

class FacultyOut(FacultyBase):
    id: int
    duration_semesters: int
    created_at: datetime
    class Config:
        from_attributes = True
