"""Saved searches → job alert emails.

Users create a saved search (name + filters + optional email). A background
scheduler periodically re-runs it, and (when SMTP is configured) sends a
digest email with the jobs that match. Without SMTP the matcher still runs
and the digest is logged — /api/alerts/{id}/run shows a preview either way.

SMTP env vars (all optional):
    SMTP_HOST (default smtp.gmail.com)   SMTP_PORT (default 587)
    SMTP_USER / SMTP_PASS                ALERT_FROM (defaults to SMTP_USER)
"""
from typing import List, Dict, Any, Tuple
import logging
import os
import smtplib
from email.message import EmailMessage

from app.scrapers.aggregator import run_all
from app import db

logger = logging.getLogger(__name__)

SMTP_HOST = os.environ.get("SMTP_HOST", "smtp.gmail.com")
SMTP_PORT = int(os.environ.get("SMTP_PORT", "587"))
SMTP_USER = os.environ.get("SMTP_USER", "")
SMTP_PASS = os.environ.get("SMTP_PASS", "")
ALERT_FROM = os.environ.get("ALERT_FROM", SMTP_USER)


def smtp_configured() -> bool:
    return bool(SMTP_USER and SMTP_PASS)


def _source_list(alert: Dict[str, Any]):
    return [alert["source"]] if alert.get("source") else None


def run_search(alert: Dict[str, Any], limit: int = 15) -> List[Dict[str, Any]]:
    """Re-run a saved search against the live feeds."""
    jobs, _total = run_all(
        query=alert.get("query", ""),
        location=alert.get("location", ""),
        job_type=alert.get("job_type", ""),
        work_mode=alert.get("work_mode", ""),
        category=alert.get("category", ""),
        limit=limit,
        sources=_source_list(alert),
    )
    return jobs[:limit]


def build_digest(alert: Dict[str, Any], jobs: List[Dict[str, Any]]) -> Tuple[str, str]:
    subject = f"Hireco alert: {len(jobs)} job{'s' if len(jobs) != 1 else ''} for \"{alert.get('name') or alert.get('query') or 'saved search'}\""
    lines = [
        f"Hi! Here are {len(jobs)} job(s) matching your saved search"
        f" {alert.get('name', '')!r} on Hireco.",
        "",
    ]
    for job in jobs:
        company = job.get("company") or "Unknown"
        title = job.get("title") or "Untitled"
        loc = job.get("location") or ""
        sal = f" · {job['salary']}" if job.get("salary") else ""
        lines.append(f"• {title} — {company} ({loc}){sal}")
        if job.get("url") and job["url"] != "#":
            lines.append(f"  {job['url']}")
    lines += ["", "— Hireco · job alerts"]
    return subject, "\n".join(lines)


def send_email(to_addr: str, subject: str, body: str) -> None:
    if not smtp_configured():
        raise RuntimeError("SMTP not configured (set SMTP_USER and SMTP_PASS)")
    msg = EmailMessage()
    msg["From"] = ALERT_FROM
    msg["To"] = to_addr
    msg["Subject"] = subject
    msg.set_content(body)
    with smtplib.SMTP(SMTP_HOST, SMTP_PORT, timeout=20) as smtp:
        smtp.starttls()
        smtp.login(SMTP_USER, SMTP_PASS)
        smtp.send_message(msg)


def run_alert(alert: Dict[str, Any], limit: int = 15, send: bool = True) -> Dict[str, Any]:
    """Run one alert; persist outcome. Returns a small report dict."""
    try:
        jobs = run_search(alert, limit=limit)
        if send and alert.get("email") and smtp_configured() and jobs:
            subject, body = build_digest(alert, jobs)
            send_email(alert["email"], subject, body)
            error = ""
        elif send and alert.get("email") and not smtp_configured():
            error = "SMTP not configured — digest not sent"
        else:
            error = ""
        db.mark_alert_run(alert["id"], len(jobs), error)
        return {"id": alert["id"], "name": alert.get("name"), "matched": len(jobs),
                "emailed": bool(alert.get("email") and smtp_configured() and jobs),
                "error": error, "jobs": jobs}
    except Exception as e:
        db.mark_alert_run(alert["id"], 0, str(e))
        logger.exception("Alert %s failed", alert.get("id"))
        return {"id": alert.get("id"), "name": alert.get("name"), "matched": 0,
                "emailed": False, "error": str(e), "jobs": []}


def run_all_alerts() -> List[Dict[str, Any]]:
    """Run every active alert; used by the scheduler and the admin endpoint."""
    results = [run_alert(a) for a in db.list_alerts(active_only=True)]
    delivered = sum(1 for r in results if r.get("emailed"))
    matched = sum(r.get("matched", 0) for r in results)
    logger.info("Alerts: %d active, %d matched jobs, %d emails sent",
                len(results), matched, delivered)
    return results
