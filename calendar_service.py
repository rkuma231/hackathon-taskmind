"""
Google Calendar API integration for TaskMind.
"""

from typing import Optional, List, Dict, Any
from datetime import datetime, timedelta
from googleapiclient.discovery import build
from .oauth_service import get_user_credentials


async def list_events(user_id: str, days_ahead: int = 7, max_results: int = 10) -> List[Dict[str, Any]]:
    """
    List upcoming calendar events for a user.
    
    Args:
        user_id: User identifier
        days_ahead: Number of days to look ahead
        max_results: Maximum events to return
    
    Returns:
        List of calendar events
    """
    try:
        credentials = await get_user_credentials(user_id)
        if not credentials:
            return []
        
        service = build("calendar", "v3", credentials=credentials)
        
        now = datetime.utcnow().isoformat() + "Z"
        end = (datetime.utcnow() + timedelta(days=days_ahead)).isoformat() + "Z"
        
        events_result = service.events().list(
            calendarId="primary",
            timeMin=now,
            timeMax=end,
            maxResults=max_results,
            singleEvents=True,
            orderBy="startTime",
        ).execute()
        
        events = events_result.get("items", [])
        
        return [
            {
                "id": event.get("id"),
                "title": event.get("summary", "No Title"),
                "start": event.get("start", {}).get("dateTime") or event.get("start", {}).get("date"),
                "end": event.get("end", {}).get("dateTime") or event.get("end", {}).get("date"),
                "description": event.get("description", ""),
                "location": event.get("location", ""),
            }
            for event in events
        ]
    
    except Exception as e:
        print(f"Error listing calendar events for {user_id}: {str(e)}")
        return []


async def create_event(
    user_id: str,
    title: str,
    start_time: str,
    end_time: str,
    description: str = "",
    location: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Create a calendar event.
    
    Args:
        user_id: User identifier
        title: Event title
        start_time: ISO 8601 format start time
        end_time: ISO 8601 format end time
        description: Event description
        location: Event location
    
    Returns:
        Created event details or None
    """
    try:
        credentials = await get_user_credentials(user_id)
        if not credentials:
            return None
        
        service = build("calendar", "v3", credentials=credentials)
        
        event = {
            "summary": title,
            "description": description,
            "location": location,
            "start": {"dateTime": start_time, "timeZone": "UTC"},
            "end": {"dateTime": end_time, "timeZone": "UTC"},
        }
        
        created_event = service.events().insert(
            calendarId="primary",
            body=event,
        ).execute()
        
        return {
            "id": created_event.get("id"),
            "title": created_event.get("summary"),
            "start": created_event.get("start", {}).get("dateTime"),
            "end": created_event.get("end", {}).get("dateTime"),
            "link": created_event.get("htmlLink"),
        }
    
    except Exception as e:
        print(f"Error creating event for {user_id}: {str(e)}")
        return None
