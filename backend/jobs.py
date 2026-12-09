"""
Registry of OCR jobs (in memory, one job per user).

A job is the background processing of a batch of PDFs. It lives inside the app process, so it keeps
running if the user closes the window or loses the connection. The registry lets the user find it
again after logging in (see /queue/status -> "job"), cancel it, and lets the server clean up
abandoned results.
"""
import os
import shutil

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
PROCESSED_DIR = os.path.join(BASE_DIR, "processed")

# session_id -> status dict (also served by GET /status/<session_id>)
processing_status = {}
# user_id -> session_id of the job that user owns (running or finished and not yet released)
user_jobs = {}

# states in which the job still uses the GPU / is working
RUNNING_STATES = ("uploading", "processing", "zipping", "cancelling")


class JobCancelled(Exception):
    """Raised inside the worker when the user asked to cancel."""


def register_job(user_id, session_id):
    user_jobs[user_id] = session_id
    if session_id in processing_status:
        processing_status[session_id]["user_id"] = user_id


def get_status(user_id):
    return processing_status.get(user_jobs.get(user_id))


def is_running(user_id):
    s = get_status(user_id)
    return bool(s and s.get("status") in RUNNING_STATES)


def job_info(user_id):
    """Public view of the user's job (None if there is none)."""
    sid = user_jobs.get(user_id)
    s = processing_status.get(sid)
    if not s or s.get("status") == "cancelled":
        return None
    return {
        "session_id": sid,
        "status": s.get("status"),
        "current_file": s.get("current_file", ""),
        "current_page": s.get("current_page", 0),
        "total_pages": s.get("total_pages", 0),
        "processed_count": s.get("processed_count", 0),
        "total_files": s.get("total_files", 0),
        "error": s.get("error"),
    }


def request_cancel(user_id):
    """Asks the running job to stop (it stops between pages). Returns True if there was one."""
    s = get_status(user_id)
    if s and s.get("status") in ("uploading", "processing", "zipping"):
        s["cancel_requested"] = True
        s["status"] = "cancelling"
        return True
    return bool(s and s.get("status") == "cancelling")


def check_cancel(session_id):
    s = processing_status.get(session_id)
    if s and s.get("cancel_requested"):
        raise JobCancelled()


def release_job(user_id, session_id=None):
    """Forgets the job of the user (files are kept until the 24 h purge)."""
    if session_id is None or user_jobs.get(user_id) == session_id:
        user_jobs.pop(user_id, None)


def drop_job(user_id, delete_files=False):
    """
    The user left / was removed from the queue. A running job is cancelled (the worker cleans up);
    a finished one is released, and its files are deleted if delete_files (abandoned results).
    """
    s = get_status(user_id)
    if not s:
        user_jobs.pop(user_id, None)
        return
    if s.get("status") in RUNNING_STATES:
        request_cancel(user_id)
        return
    sid = user_jobs.pop(user_id, None)
    if delete_files and sid:
        shutil.rmtree(os.path.join(PROCESSED_DIR, sid), ignore_errors=True)
        processing_status.pop(sid, None)
