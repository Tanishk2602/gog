from datetime import timedelta
from django.utils import timezone

PRIORITY_TO_SCORE = {
    'low': 0,
    'medium': 1,
    'high': 2,
    'critical': 3,
}

SCORE_TO_PRIORITY = {
    0: 'low',
    1: 'medium',
    2: 'high',
    3: 'critical',
}

SLA_DELTAS = {
    'critical': timedelta(minutes=2),
    'high': timedelta(hours=24),
    'medium': timedelta(days=3),
    'low': timedelta(days=7),
}

SAFETY_KEYWORDS = ('fire', 'injury', 'unconscious', 'threat', 'stuck')


def route_and_prioritize_incident(incident):
    """Set department, priority score, and SLA due_at on an Incident instance."""
    incident.department = incident.category.department

    score = PRIORITY_TO_SCORE.get(incident.category.default_priority, 1)

    if incident.is_emergency:
        score += 1

    desc_lower = (incident.description or '').lower()
    if any(keyword in desc_lower for keyword in SAFETY_KEYWORDS):
        score += 1

    clamped_score = min(score, 3)
    priority = SCORE_TO_PRIORITY[clamped_score]

    incident.priority = priority
    base_time = incident.created_at or timezone.now()
    incident.due_at = base_time + SLA_DELTAS[priority]
    return incident
