import datetime
from sqlalchemy.orm import Session
from database import QueueStatus, User
from sqlalchemy import asc
from jobs import drop_job

# Timeouts in minutes
TIMEOUT_LOGIN_COURTESY = 10 # Time to start processing after becoming active (No queue)
TIMEOUT_DOWNLOAD_COURTESY = 5 # Time to download after processing (also the time an abandoned result is kept)
TIMEOUT_HEARTBEAT = 6.0 # 6 minutes without heartbeat to be considered offline

def join_queue(db: Session, user_id: int):
    # Check if already in queue
    entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
    if not entry:
        entry = QueueStatus(user_id=user_id, status="waiting")
        db.add(entry)
        db.commit()
        db.refresh(entry)
    return entry

def leave_queue(db: Session, user_id: int):
    entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
    if entry:
        db.delete(entry)
        db.commit()

def update_heartbeat(db: Session, user_id: int):
    entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
    if entry:
        entry.last_heartbeat = datetime.datetime.utcnow()
        db.commit()

def get_user_position(db: Session, user_id: int):
    # Get all queue entries ordered by join time
    queue = db.query(QueueStatus).order_by(asc(QueueStatus.joined_at)).all()
    
    active_user = None
    position = -1
    
    for idx, entry in enumerate(queue):
        if entry.status in ["active", "downloading"]:
            active_user = entry
        
        if entry.user_id == user_id:
            # If I am active, position 0. If someone else is active, I am idx (approx)
            # Logic: 
            # If there is an active user, they are at the "head".
            # Everyone else is waiting.
            pass

    # Re-query to be precise
    # 1. Is there an active user?
    active = db.query(QueueStatus).filter(QueueStatus.status.in_(["active", "processing", "downloading"])).first()
    
    my_entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
    if not my_entry:
        return {"status": "not_in_queue", "position": -1}

    # Check if I am the active user
    if my_entry.status in ["active", "processing", "downloading"]:
        # Calculate remaining time
        now = datetime.datetime.utcnow()
        if not my_entry.promoted_at:
            my_entry.promoted_at = now
            db.commit()
            
        time_since_action = (now - my_entry.promoted_at).total_seconds() / 60
        remaining_minutes = 0
        
        waiting_count = db.query(QueueStatus).filter(QueueStatus.status == "waiting").count()
        
        if my_entry.status == "active":
            if waiting_count > 0:
                remaining_minutes = 5 - time_since_action
            else:
                remaining_minutes = TIMEOUT_LOGIN_COURTESY - time_since_action
        elif my_entry.status == "downloading":
             remaining_minutes = TIMEOUT_DOWNLOAD_COURTESY - time_since_action
        elif my_entry.status == "processing":
             remaining_minutes = 999 # No limit while processing
             
        remaining_seconds = max(0, int(remaining_minutes * 60))
        
        return {"status": my_entry.status, "position": 0, "time_remaining": remaining_seconds}

    # If I am not active, count users ahead of me
    users_ahead = db.query(QueueStatus).filter(
        QueueStatus.joined_at < my_entry.joined_at,
        QueueStatus.status == "waiting"
    ).count()
    
    # If there is an active user, add 1 to position (because they are occupying the resource)
    if active:
        users_ahead += 1
        
    return {"status": "waiting", "position": users_ahead}

def check_queue_state(db: Session):
    """
    Main logic to rotate queue and enforce timeouts.
    Should be called periodically.
    """
    now = datetime.datetime.utcnow()
    
    # 1. Check timeouts for active/downloading users
    active_entry = db.query(QueueStatus).filter(QueueStatus.status.in_(["active", "processing", "downloading"])).first()
    
    if active_entry:
        # Check Heartbeat (DISABLED as per user request to avoid conflicts)
        # time_since_heartbeat = (now - active_entry.last_heartbeat).total_seconds() / 60
        
        # Only enforce heartbeat if NOT processing
        # if active_entry.status != "processing" and time_since_heartbeat > TIMEOUT_HEARTBEAT:
        #     print(f"User {active_entry.user_id} timed out (heartbeat). Removing.")
        #     db.delete(active_entry)
        #     db.commit()
        #     active_entry = None
        # else:
        if True: # Heartbeat disabled, proceed to inactivity checks
            # Check Inactivity / Courtesy Timeouts
            
            # Count waiting users
            waiting_count = db.query(QueueStatus).filter(QueueStatus.status == "waiting").count()
            
            # Calculate time since last "promotion" or action
            # If promoted_at is None (legacy), treat as now
            if not active_entry.promoted_at:
                active_entry.promoted_at = now
                db.commit()
            
            time_since_action = (now - active_entry.promoted_at).total_seconds() / 60
            
            # Logic:
            # 'active' (Idle/Ready): 1 minute max if people are waiting. 5 mins if no one waiting.
            # 'processing': Generous timeout (e.g. 20 mins) or rely on heartbeat.
            # 'downloading': 2 minutes max.
            
            should_kick = False
            
            if active_entry.status == "active":
                if waiting_count > 0 and time_since_action > 5: # 5 minute strict if queue
                    print(f"User {active_entry.user_id} timed out (inactivity with queue).")
                    should_kick = True
                elif time_since_action > TIMEOUT_LOGIN_COURTESY: # 10 mins default
                    print(f"User {active_entry.user_id} timed out (inactivity default).")
                    should_kick = True
                    
            elif active_entry.status == "downloading":
                if time_since_action > TIMEOUT_DOWNLOAD_COURTESY:
                    print(f"User {active_entry.user_id} timed out (downloading).")
                    should_kick = True
            
            if should_kick:
                # Abandoned: free the job (an idle user has none; a user that never came back for the
                # finished result loses it)
                drop_job(active_entry.user_id, delete_files=True)
                db.delete(active_entry)
                db.commit()
                active_entry = None

    # 2. If no active user, promote the next waiting user
    if not active_entry:
        next_user = db.query(QueueStatus).filter(QueueStatus.status == "waiting").order_by(asc(QueueStatus.joined_at)).first()
        if next_user:
            next_user.status = "active"
            next_user.last_heartbeat = now
            next_user.promoted_at = now
            # Reset joined_at to now? No, keep original to respect FIFO if logic changes.
            db.commit()
            print(f"User {next_user.user_id} promoted to active.")

def set_status(db: Session, user_id: int, status: str):
    entry = db.query(QueueStatus).filter(QueueStatus.user_id == user_id).first()
    if entry:
        entry.status = status
        entry.promoted_at = datetime.datetime.utcnow() # Reset timer on status change
        db.commit()
