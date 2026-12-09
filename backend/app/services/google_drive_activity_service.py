# backend/app/services/google_drive_activity_service.py
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError


class GoogleDriveActivityService:
    """
    Finds out who last changed a Drive file and when, for the activity log.

    Uses the Drive API's own file metadata (lastModifyingUser, modifiedTime),
    which works under the narrow `drive.file` scope. The Drive Activity API
    gave more detail but needs the `drive.activity.readonly` scope, which
    Google treats as restricted (verification plus a yearly security
    assessment), so Lawmate no longer asks for it.

    Used by the task that processes Drive webhook events: the webhook only
    gives us a file_id; this tells us who changed it and when.
    """

    def __init__(self, credentials: Credentials):
        self.credentials = credentials
        self._client = None

    @property
    def client(self):
        if not self._client:
            self._client = build("drive", "v3", credentials=self.credentials)
        return self._client

    async def get_latest_activity(self, file_id: str) -> dict | None:
        """
        The most recent change to a file, shaped like:
        {"editor_name": "Chidi Okeke", "editor_email": "chidi@firm.ng",
         "change_type": "edit", "timestamp": "2026-06-15T14:32:00Z"}
        or None when the file can't be read.
        """
        try:
            meta = (
                self.client.files()
                .get(
                    fileId=file_id,
                    fields="modifiedTime,trashed,lastModifyingUser(displayName,emailAddress)",
                )
                .execute()
            )
        except HttpError:
            # Non-fatal: webhook processing continues even if the file can't be read
            return None
        return _parse_file_metadata(meta)


def _parse_file_metadata(meta: dict) -> dict | None:
    if not meta:
        return None
    user = meta.get("lastModifyingUser") or {}
    return {
        "editor_name": user.get("displayName") or "Unknown user",
        "editor_email": user.get("emailAddress"),
        "change_type": "delete" if meta.get("trashed") else "edit",
        "timestamp": meta.get("modifiedTime"),
    }
