"""
Job Refresh Service for Hireco.

Periodically re-checks previously scraped job URLs to verify they're still active.
Removes expired listings and updates job metadata.
"""
from typing import List, Dict, Any, Optional
import asyncio
import logging
from datetime import datetime, timedelta

from app.scrapers.base import BaseScraper
import app.db as db

logger = logging.getLogger(__name__)


class JobRefresher:
    """Refreshes job listings to check validity."""
    
    def __init__(self, max_age_days: int = 30, check_interval_hours: int = 24):
        self.max_age_days = max_age_days
        self.check_interval_hours = check_interval_hours
        self.scraper = BaseScraper()
    
    def is_job_expired(self, job: Dict[str, Any]) -> bool:
        """Check if a job appears to be expired based on age."""
        posted = job.get('posted_date', '')
        if not posted:
            return False  # Unknown date, don't expire
        
        try:
            for fmt in ("%d %b %Y", "%d %B %Y", "%Y-%m-%d", "%b %d, %Y"):
                try:
                    posted_dt = datetime.strptime(posted.strip(), fmt)
                    break
                except ValueError:
                    continue
            else:
                return False
            
            age = datetime.now() - posted_dt
            return age.days > self.max_age_days
        except Exception:
            return False
    
    async def check_job_url(self, url: str) -> Dict[str, Any]:
        """Check if a job URL is still accessible and return updated data."""
        try:
            soup = await asyncio.to_thread(self.scraper.fetch, url)
            if not soup:
                return {"status": "not_found", "url": url}
            
            # Check for common expired/removed indicators
            page_text = soup.get_text().lower()
            expired_indicators = [
                "job has been filled",
                "position has been filled",
                "no longer accepting applications",
                "this job has expired",
                "job posting has expired",
                "position closed",
                "role has been filled",
                "application deadline has passed",
                "404",
                "page not found",
                "job not found",
            ]
            
            for indicator in expired_indicators:
                if indicator in page_text:
                    return {"status": "expired", "url": url, "indicator": indicator}
            
            return {"status": "active", "url": url}
        except Exception as e:
            logger.warning(f"Error checking job URL {url}: {e}")
            return {"status": "error", "url": url, "error": str(e)}
    
    async def refresh_jobs(self, job_ids: Optional[List[str]] = None, limit: int = 1000) -> Dict[str, Any]:
        """Refresh a batch of jobs from the database."""
        results = {"checked": 0, "active": 0, "expired": 0, "removed": 0, "errors": 0}
        
        try:
            with db._connect() as conn:
                if job_ids:
                    placeholders = ','.join('?' * len(job_ids))
                    query = f"SELECT * FROM jobs WHERE uid IN ({placeholders}) AND is_active = 1"
                    rows = conn.execute(query, job_ids).fetchall()
                else:
                    # Get jobs that haven't been checked recently
                    cutoff = (datetime.now() - timedelta(hours=self.check_interval_hours)).isoformat()
                    query = """
                        SELECT * FROM jobs 
                        WHERE is_active = 1 
                        AND (last_checked IS NULL OR last_checked < ?)
                        ORDER BY posted_date DESC
                        LIMIT ?
                    """
                    rows = conn.execute(query, (cutoff, limit)).fetchall()
                
                jobs = [dict(r) for r in rows]
        except Exception as e:
            logger.error(f"Failed to fetch jobs for refresh: {e}")
            return results
        
        # Check each job URL
        for job in jobs:
            results["checked"] += 1
            url = job.get('url', '')
            if not url or url == '#':
                results["errors"] += 1
                continue
            
            check_result = await self.check_job_url(url)
            
            try:
                with db._connect() as conn:
                    now = datetime.now().isoformat()
                    if check_result["status"] == "active":
                        results["active"] += 1
                        conn.execute(
                            "UPDATE jobs SET last_checked = ?, updated_at = ? WHERE uid = ?",
                            (now, now, job['uid'])
                        )
                    elif check_result["status"] in ("expired", "not_found"):
                        results["expired"] += 1
                        # Mark as inactive instead of deleting to preserve history
                        conn.execute(
                            "UPDATE jobs SET is_active = 0, last_checked = ?, updated_at = ? WHERE uid = ?",
                            (now, now, job['uid'])
                        )
                        results["removed"] += 1
                    else:
                        results["errors"] += 1
                    conn.commit()
            except Exception as e:
                logger.error(f"Failed to update job {job.get('uid')}: {e}")
                results["errors"] += 1
        
        logger.info(f"Job refresh complete: {results}")
        return results


# Celery task for periodic refresh
async def run_job_refresh(job_ids: Optional[List[str]] = None, limit: int = 1000) -> Dict[str, Any]:
    """Run job refresh as a background task."""
    refresher = JobRefresher()
    return await refresher.refresh_jobs(job_ids, limit)


def run_job_refresh_sync(job_ids: Optional[List[str]] = None, limit: int = 1000) -> Dict[str, Any]:
    """Synchronous version for Celery."""
    return asyncio.run(run_job_refresh(job_ids, limit))
