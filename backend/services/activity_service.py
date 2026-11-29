from backend.models.activity_log import ActivityLog

def log_activity(db, action, status, details):
    db.add(ActivityLog(action=action, status=status, details=str(details)[:4000]))
    db.commit()
