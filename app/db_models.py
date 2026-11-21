"""SQLAlchemy models for Alembic migrations.

These mirror the schema created in app.db.init_db()
"""
from sqlalchemy import (
    Column, Integer, String, Text, Boolean, DateTime, ForeignKey, UniqueConstraint, Index
)
from sqlalchemy.orm import declarative_base
from datetime import datetime

Base = declarative_base()


class User(Base):
    __tablename__ = 'users'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    email = Column(String(255), unique=True, nullable=False)
    password_hash = Column(String(255), nullable=False, default='')
    full_name = Column(String(255), default='')
    role = Column(String(50), nullable=False, default='jobseeker')
    avatar_url = Column(String(500), default='')
    provider = Column(String(50), default='email')
    headline = Column(String(500), default='')
    skills = Column(Text, default='')
    location = Column(String(255), default='')
    bio = Column(Text, default='')
    github_url = Column(String(500), default='')
    linkedin_url = Column(String(500), default='')
    twitter_url = Column(String(500), default='')
    dribbble_url = Column(String(500), default='')
    behance_url = Column(String(500), default='')
    medium_url = Column(String(500), default='')
    stackoverflow_url = Column(String(500), default='')
    portfolio_url = Column(String(500), default='')
    availability = Column(String(50), default='open')
    salary_min = Column(Integer, default=0)
    salary_max = Column(Integer, default=0)
    salary_currency = Column(String(10), default='INR')
    salary_equity = Column(String(100), default='')
    preferred_locations = Column(Text, default='')
    preferred_job_types = Column(Text, default='')
    preferred_work_modes = Column(Text, default='')
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_login_at = Column(DateTime, default='')
    updated_at = Column(DateTime, default='')


class LoginActivity(Base):
    __tablename__ = 'login_activity'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(String(50), default='')
    email = Column(String(255), nullable=False)
    login_type = Column(String(50), default='user')
    ip_address = Column(String(100), default='')
    user_agent = Column(Text, default='')
    logged_at = Column(DateTime, nullable=False)
    
    __table_args__ = (
        Index('idx_login_activity_email', 'email'),
        Index('idx_login_activity_time', 'logged_at'),
    )


class PostedJob(Base):
    __tablename__ = 'posted_jobs'
    
    uid = Column(String(64), primary_key=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    location = Column(String(255), nullable=False)
    job_type = Column(String(50), default='full-time')
    work_mode = Column(String(50), default='onsite')
    category = Column(String(50), default='other')
    salary = Column(Text, default='')
    description = Column(Text, default='')
    url = Column(Text, default='#')
    source = Column(String(50), default='employer')
    posted_date = Column(String(100), default='')
    skills = Column(Text, default='')
    company_size = Column(String(100), default='')
    company_industry = Column(String(100), default='')
    company_logo = Column(String(500), default='')
    verified = Column(Boolean, default=False)
    promoted = Column(Boolean, default=False)
    website = Column(String(500), default='')
    contact_email = Column(String(255), default='')
    employer_id = Column(Integer, default=0)
    status = Column(String(50), default='active')
    expires_at = Column(String(100), default='')
    views = Column(Integer, default=0)
    applies = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_posted_jobs_employer', 'employer_id'),
        Index('idx_posted_jobs_status', 'status'),
    )


class SavedJob(Base):
    __tablename__ = 'saved_jobs'
    
    uid = Column(String(64), primary_key=True)
    payload = Column(Text, nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class SavedSearch(Base):
    __tablename__ = 'saved_searches'
    
    id = Column(String(64), primary_key=True)
    name = Column(String(255), nullable=False)
    email = Column(String(255), default='')
    query = Column(Text, default='')
    location = Column(String(255), default='')
    category = Column(String(50), default='')
    job_type = Column(String(50), default='')
    work_mode = Column(String(50), default='')
    source = Column(String(50), default='')
    active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    last_run_at = Column(String(100), default='')
    last_result_count = Column(Integer, default=0)
    last_error = Column(Text, default='')
    
    __table_args__ = (
        Index('idx_saved_searches_active', 'active'),
    )


class TrackedJob(Base):
    __tablename__ = 'tracked_jobs'
    
    id = Column(String(64), primary_key=True)
    uid = Column(String(64), default='')
    url = Column(Text, default='')
    title = Column(String(255), nullable=False)
    company = Column(String(255), default='')
    location = Column(String(255), default='')
    source = Column(String(50), default='')
    status = Column(String(50), default='applied')
    note = Column(Text, default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_tracked_status', 'status'),
    )


class UserExperience(Base):
    __tablename__ = 'user_experience'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    company = Column(String(255), nullable=False)
    title = Column(String(255), nullable=False)
    location = Column(String(255), default='')
    description = Column(Text, default='')
    start_date = Column(String(50), nullable=False)
    end_date = Column(String(50), default='')
    is_current = Column(Boolean, default=False)
    skills = Column(Text, default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_user_experience_user', 'user_id'),
    )


class UserEducation(Base):
    __tablename__ = 'user_education'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    institution = Column(String(255), nullable=False)
    degree = Column(String(255), nullable=False)
    field_of_study = Column(String(255), default='')
    start_year = Column(Integer)
    end_year = Column(Integer)
    grade = Column(String(50), default='')
    description = Column(Text, default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_user_education_user', 'user_id'),
    )


class UserCertification(Base):
    __tablename__ = 'user_certifications'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    name = Column(String(255), nullable=False)
    issuer = Column(String(255), nullable=False)
    issue_date = Column(String(50), nullable=False)
    expiry_date = Column(String(50), default='')
    credential_id = Column(String(255), default='')
    credential_url = Column(String(500), default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_user_certifications_user', 'user_id'),
    )


class UserLanguage(Base):
    __tablename__ = 'user_languages'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    language = Column(String(100), nullable=False)
    proficiency = Column(String(50), default='conversational')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_user_languages_user', 'user_id'),
    )


class Resume(Base):
    __tablename__ = 'resumes'
    
    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    version = Column(Integer, default=1)
    filename = Column(String(255), nullable=False)
    file_type = Column(String(50), nullable=False)
    file_path = Column(String(500))
    extracted_text = Column(Text)
    skills = Column(Text)
    suggested_role = Column(String(255))
    experience_years = Column(Integer, default=0)
    seniority = Column(String(50))
    skill_categories = Column(Text)
    is_primary = Column(Boolean, default=False)
    is_public = Column(Boolean, default=False)
    share_token = Column(String(64))
    share_expires = Column(String(100))
    view_count = Column(Integer, default=0)
    download_count = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_resumes_user', 'user_id'),
        Index('idx_resumes_share_token', 'share_token', unique=True),
    )


class JobApplication(Base):
    __tablename__ = 'job_applications'
    
    id = Column(String(64), primary_key=True)
    job_uid = Column(String(64), ForeignKey('posted_jobs.uid', ondelete='CASCADE'), nullable=False)
    job_title = Column(String(255), nullable=False)
    company = Column(String(255), nullable=False)
    candidate_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    resume_id = Column(String(64), ForeignKey('resumes.id', ondelete='SET NULL'))
    cover_letter = Column(Text, default='')
    status = Column(String(50), default='applied')
    stage = Column(String(50), default='applied')
    source = Column(String(50), default='direct')
    notes = Column(Text, default='')
    employer_rating = Column(Integer, default=0)
    employer_feedback = Column(Text, default='')
    applied_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_applications_job', 'job_uid'),
        Index('idx_applications_candidate', 'candidate_id'),
        Index('idx_applications_status', 'status'),
    )


class Interview(Base):
    __tablename__ = 'interviews'
    
    id = Column(String(64), primary_key=True)
    application_id = Column(String(64), ForeignKey('job_applications.id', ondelete='CASCADE'), nullable=False)
    type = Column(String(50), default='video')
    scheduled_at = Column(DateTime, nullable=False)
    duration_min = Column(Integer, default=60)
    timezone = Column(String(50), default='UTC')
    meeting_link = Column(String(500), default='')
    location = Column(String(255), default='')
    interviewers = Column(Text)
    status = Column(String(50), default='scheduled')
    feedback = Column(Text, default='')
    rating = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_interviews_application', 'application_id'),
        Index('idx_interviews_scheduled', 'scheduled_at'),
    )


class Company(Base):
    __tablename__ = 'companies'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False, unique=True)
    slug = Column(String(255), nullable=False, unique=True)
    description = Column(Text, default='')
    logo_url = Column(String(500), default='')
    banner_url = Column(String(500), default='')
    website = Column(String(500), default='')
    linkedin = Column(String(500), default='')
    twitter = Column(String(500), default='')
    github = Column(String(500), default='')
    size = Column(String(50), default='')
    industry = Column(String(100), default='')
    founded_year = Column(Integer)
    headquarters = Column(String(255), default='')
    benefits = Column(Text, default='')
    culture = Column(Text, default='')
    tech_stack = Column(Text, default='')
    is_verified = Column(Boolean, default=False)
    is_published = Column(Boolean, default=False)
    owner_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default='')
    
    __table_args__ = (
        Index('idx_companies_owner', 'owner_id'),
    )


class CompanyMember(Base):
    __tablename__ = 'company_members'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    company_id = Column(Integer, ForeignKey('companies.id', ondelete='CASCADE'), nullable=False)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    role = Column(String(50), default='member')
    permissions = Column(Text, default='')
    joined_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        UniqueConstraint('company_id', 'user_id', name='uq_company_user'),
    )


class Notification(Base):
    __tablename__ = 'notifications'
    
    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    type = Column(String(50), nullable=False)
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    data = Column(Text, default='')
    is_read = Column(Boolean, default=False)
    read_at = Column(String(100), default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_notifications_user', 'user_id'),
        Index('idx_notifications_read', 'user_id', 'is_read'),
    )


class MessageAttachment(Base):
    __tablename__ = 'message_attachments'
    
    id = Column(String(64), primary_key=True)
    message_id = Column(String(64), nullable=False)
    filename = Column(String(255), nullable=False)
    file_type = Column(String(100), nullable=False)
    file_size = Column(Integer, nullable=False)
    file_path = Column(String(500), nullable=False)
    thumbnail = Column(String(500), default='')
    uploaded_by = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class UserFollow(Base):
    __tablename__ = 'user_follows'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    requester_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    target_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    status = Column(String(20), default='pending')  # pending, accepted, declined, blocked
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        UniqueConstraint('requester_id', 'target_id', name='uq_follow'),
        Index('idx_follows_lookup', 'requester_id', 'target_id', 'status'),
        Index('idx_follows_target', 'target_id', 'status'),
    )


class DirectConversation(Base):
    __tablename__ = 'direct_conversations'
    
    id = Column(String(64), primary_key=True)
    user_a_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    user_b_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    last_message_text = Column(Text, default='')
    last_message_at = Column(DateTime, nullable=False)
    unread_user_a = Column(Integer, default=0)
    unread_user_b = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        UniqueConstraint('user_a_id', 'user_b_id', name='uq_conversation'),
        Index('idx_conv_users', 'user_a_id', 'user_b_id'),
    )


class DirectMessage(Base):
    __tablename__ = 'direct_messages'
    
    id = Column(String(64), primary_key=True)
    conversation_id = Column(String(64), ForeignKey('direct_conversations.id', ondelete='CASCADE'), nullable=False)
    sender_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    receiver_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    content = Column(Text, nullable=False)
    job_id_attachment = Column(String(64), default='')
    is_read = Column(Boolean, default=False)
    read_at = Column(String(100), default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_msg_conv_time', 'conversation_id', 'created_at'),
        Index('idx_msg_recv_read', 'receiver_id', 'is_read'),
    )


class DataExportRequest(Base):
    __tablename__ = 'data_export_requests'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False)
    status = Column(String(20), default='pending')  # pending, completed, failed
    download_url = Column(String(500), default='')
    error = Column(Text, default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    completed_at = Column(DateTime)


class TwoFactorAuth(Base):
    __tablename__ = 'two_factor_auth'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True)
    secret = Column(String(255), nullable=False)
    is_enabled = Column(Boolean, default=False)
    backup_codes = Column(Text)
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at = Column(DateTime, default=datetime.utcnow, nullable=False)


class AdminAuditLog(Base):
    __tablename__ = 'admin_audit_logs'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    admin_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    action = Column(String(100), nullable=False)
    target_type = Column(String(50))
    target_id = Column(String(100))
    details = Column(Text)
    ip_address = Column(String(100))
    user_agent = Column(String(500))
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)


# Ingested jobs (scraper cache)
class IngestedJob(Base):
    __tablename__ = 'ingested_jobs'
    
    id = Column(String(64), primary_key=True)
    title = Column(String(255), nullable=False)
    company = Column(String(255), default='')
    location = Column(String(255), default='')
    description = Column(Text, default='')
    skills = Column(Text, default='')
    url = Column(Text, default='')
    source = Column(String(50), default='')
    category = Column(String(50), default='')
    job_type = Column(String(50), default='')
    work_mode = Column(String(50), default='')
    salary = Column(Text, default='')
    posted_date = Column(String(100), default='')
    first_seen = Column(DateTime, nullable=False)
    last_seen = Column(DateTime, nullable=False)
    times_seen = Column(Integer, default=1)
    
    __table_args__ = (
        Index('idx_ingested_source', 'source'),
        Index('idx_ingested_seen', 'last_seen'),
    )


class AnalyticsEvent(Base):
    __tablename__ = 'analytics_events'
    
    id = Column(String(64), primary_key=True)
    user_id = Column(Integer, ForeignKey('users.id', ondelete='SET NULL'))
    event_type = Column(String(100), nullable=False)
    event_data = Column(Text, default='')
    session_id = Column(String(100), default='')
    ip_address = Column(String(100), default='')
    user_agent = Column(String(500), default='')
    created_at = Column(DateTime, default=datetime.utcnow, nullable=False)
    
    __table_args__ = (
        Index('idx_analytics_user', 'user_id'),
        Index('idx_analytics_type', 'event_type'),
        Index('idx_analytics_created', 'created_at'),
    )


class AnalyticsDailyRollup(Base):
    __tablename__ = 'analytics_daily_rollup'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    date = Column(String(10), nullable=False)
    event_type = Column(String(100), nullable=False)
    count = Column(Integer, default=0)
    unique_users = Column(Integer, default=0)
    
    __table_args__ = (
        UniqueConstraint('date', 'event_type', name='uq_daily_rollup'),
    )


class AnalyticsSearchQuery(Base):
    __tablename__ = 'analytics_search_queries'
    
    id = Column(Integer, primary_key=True, autoincrement=True)
    query = Column(String(255), nullable=False)
    count = Column(Integer, default=1)
    last_seen = Column(DateTime, default=datetime.utcnow)
    results_count = Column(Integer, default=0)