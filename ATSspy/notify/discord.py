from datetime import datetime

import httpx

from ATSspy import config
from ATSspy.log import get_logger
from ATSspy.models import JobPosting

log = get_logger("notify.discord")


def send_discord(
    job: JobPosting,
    rule_name: str | None = None,
    webhook_url: str | None = config.DISCORD_WEBHOOK,
) -> bool:
    if not webhook_url:
        log.warning("no webhook URL configured — skipping Discord alert")
        return False

    if isinstance(job.date, datetime):
        posted_date = job.date.strftime("%B %d")
    elif isinstance(job.date, str):
        posted_date = job.date
    else:
        posted_date = 'N/A'

    payload = {
        "embeds": [
            {
                "title": job.title,
                "url": job.url,
                "description": f"🚨 New posting at **{job.company}**",
                "color": 0x5865F2,
                "fields": [
                    {"name": "Location", "value": job.location or "Location not listed", "inline": True},
                    {"name": "Posted", "value": posted_date, "inline": True},
                ],
                "footer": {"text": f"Matched: {rule_name}"} if rule_name else {},
            }
        ]
    }

    try:
        res = httpx.post(webhook_url, json=payload, timeout=config.DISCORD_TIMEOUT)
        if res.status_code == 429:
            retry_after = res.json().get("retry_after", "?")
            log.warning("Discord rate limited, retry after %ss", retry_after)
            return False
        res.raise_for_status()
        return True
    except httpx.HTTPError as e:
        log.warning("Discord send failed for %s / %s: %s", job.company, job.title, e)
        return False
