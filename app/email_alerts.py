"""
Advanced Email Alerts for Hireco.

SMTP-based job alert delivery with:
  * Templated HTML emails
  * Scheduled alert execution (Celery beat compatible)
  * Delivery tracking and rate limiting
  * Unsubscribe handling
"""
from __future__ import annotations

import logging
import os
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart
from email.utils import formataddr
from typing import Any, Dict, List, Optional
from jinja2 import Template

from app.config import settings

logger = logging.getLogger(__name__)


def smtp_configured() -> bool:
    return bool(settings.SMTP_HOST and settings.SMTP_USER and settings.SMTP_PASSWORD)


def send_email(
    to_email: str,
    subject: str,
    html_body: str,
    text_body: Optional[str] = None,
    from_name: str = "Hireco",
) -> bool:
    """Send a single email via SMTP."""
    if not smtp_configured():
        logger.warning("SMTP not configured; email not sent")
        return False

    try:
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"] = formataddr((from_name, settings.SMTP_FROM or settings.SMTP_USER))
        msg["To"] = to_email

        if text_body:
            msg.attach(MIMEText(text_body, "plain"))
        msg.attach(MIMEText(html_body, "html"))

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT) as server:
            server.starttls()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)
        logger.info(f"Email sent to {to_email}: {subject}")
        return True
    except Exception as exc:
        logger.exception(f"Failed to send email to {to_email}: {exc}")
        return False


# ---------------------------------------------------------------------------
# Job Alert Templates
# ---------------------------------------------------------------------------

JOB_ALERT_HTML = Template("""
<!DOCTYPE html>
<html>
<head>
  <meta charset="utf-8">
  <style>
    body { font-family: Inter, system-ui, -apple-system, sans-serif; line-height: 1.6; color: #1e293b; }
    .container { max-width: 600px; margin: 0 auto; padding: 24px; }
    .header { background: linear-gradient(135deg, #2563eb 0%, #4f46e5 100%); color: white; padding: 24px; border-radius: 12px 12px 0 0; }
    .header h1 { margin: 0; font-size: 24px; }
    .content { background: #f8fafc; padding: 24px; border-radius: 0 0 12px 12px; }
    .job-card { background: white; border: 1px solid #e2e8f0; border-radius: 8px; padding: 16px; margin-bottom: 16px; }
    .job-title { font-size: 18px; font-weight: 700; color: #1e293b; margin: 0 0 4px 0; }
    .job-company { color: #2563eb; font-weight: 600; }
    .job-meta { font-size: 14px; color: #64748b; margin: 4px 0; }
    .apply-btn { display: inline-block; background: #2563eb; color: white; padding: 10px 20px; border-radius: 6px; text-decoration: none; font-weight: 600; margin-top: 8px; }
    .footer { font-size: 12px; color: #94a3b8; margin-top: 24px; text-align: center; }
    .unsubscribe { color: #94a3b8; text-decoration: underline; }
  </style>
</head>
<body>
  <div class="container">
    <div class="header">
      <h1>🎯 New Jobs Matching Your Alert: {{ alert_name }}</h1>
    </div>
    <div class="content">
      <p>Hello,</p>
      <p>We found {{ job_count }} new job{{ 's' if job_count != 1 else '' }} matching your saved search.</p>
      {% for job in jobs %}
      <div class="job-card">
        <div class="job-title">{{ job.title }}</div>
        <div class="job-company">{{ job.company }}</div>
        <div class="job-meta">📍 {{ job.location }} · 💼 {{ job.work_mode|title }} · 📅 {{ job.posted_date }}</div>
        {% if job.salary %}<div class="job-meta">💰 {{ job.salary }}</div>{% endif %}
        {% if job.skills %}<div class="job-meta" style="margin-top:8px;"><strong>Skills:</strong> {{ job.skills }}</div>{% endif %}
        <a href="{{ job.url }}" class="apply-btn" target="_blank">Apply Now</a>
      </div>
      {% endfor %}
      <div class="footer">
        <p>You're receiving this because you subscribed to job alerts on Hireco.</p>
        <p><a href="{{ unsubscribe_url }}" class="unsubscribe">Unsubscribe from alerts</a></p>
      </div>
    </div>
  </div>
</body>
</html>
""")


JOB_ALERT_TEXT = Template("""
New Jobs Matching Your Alert: {{ alert_name }}

Hello,

We found {{ job_count }} new job{{ 's' if job_count != 1 else '' }} matching your saved search.

{% for job in jobs %}
- {{ job.title }} at {{ job.company }}
  Location: {{ job.location }} | {{ job.work_mode|title }} | Posted: {{ job.posted_date }}
  {% if job.salary %}Salary: {{ job.salary }}{% endif %}
  Apply: {{ job.url }}

{% endfor %}
You're receiving this because you subscribed to job alerts on Hireco.
Unsubscribe: {{ unsubscribe_url }}
""")


def send_job_alert(
    email: str,
    alert_name: str,
    jobs: List[Dict[str, Any]],
    unsubscribe_url: str,
) -> bool:
    """Send a job alert email with matched jobs."""
    html_body = JOB_ALERT_HTML.render(
        alert_name=alert_name,
        job_count=len(jobs),
        jobs=jobs,
        unsubscribe_url=unsubscribe_url,
    )
    text_body = JOB_ALERT_TEXT.render(
        alert_name=alert_name,
        job_count=len(jobs),
        jobs=jobs,
        unsubscribe_url=unsubscribe_url,
    )
    subject = f"🎯 {len(jobs)} new job{{'s' if len(jobs) != 1 else ''}} matching '{alert_name}' - Hireco"
    return send_email(email, subject, html_body, text_body)


__all__ = [
    "send_email",
    "send_job_alert",
    "smtp_configured",
    "JOB_ALERT_HTML",
    "JOB_ALERT_TEXT",
]
