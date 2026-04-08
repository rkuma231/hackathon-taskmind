"""
Google Tasks API integration for TaskMind.
"""

from typing import Optional, List, Dict, Any
from googleapiclient.discovery import build
from .oauth_service import get_user_credentials


async def list_tasks(user_id: str, max_results: int = 20) -> List[Dict[str, Any]]:
    """
    List tasks for a user.
    
    Args:
        user_id: User identifier
        max_results: Maximum tasks to return
    
    Returns:
        List of tasks
    """
    try:
        credentials = await get_user_credentials(user_id)
        if not credentials:
            return []
        
        service = build("tasks", "v1", credentials=credentials)
        
        tasklists = service.tasklists().list().execute()
        tasklist_id = tasklists.get("items", [{}])[0].get("id")
        
        if not tasklist_id:
            return []
        
        tasks_result = service.tasks().list(
            tasklist=tasklist_id,
            maxResults=max_results,
            showCompleted=True,
        ).execute()
        
        tasks = tasks_result.get("items", [])
        
        return [
            {
                "id": task.get("id"),
                "title": task.get("title", "No Title"),
                "due": task.get("due"),
                "status": task.get("status", "needsAction"),
                "notes": task.get("notes", ""),
            }
            for task in tasks
        ]
    
    except Exception as e:
        print(f"Error listing tasks for {user_id}: {str(e)}")
        return []


async def create_task(
    user_id: str,
    title: str,
    due_date: Optional[str] = None,
    notes: str = "",
) -> Optional[Dict[str, Any]]:
    """
    Create a task.
    
    Args:
        user_id: User identifier
        title: Task title
        due_date: Optional due date in ISO 8601 format
        notes: Task notes/description
    
    Returns:
        Created task details or None
    """
    try:
        credentials = await get_user_credentials(user_id)
        if not credentials:
            return None
        
        service = build("tasks", "v1", credentials=credentials)
        
        tasklists = service.tasklists().list().execute()
        tasklist_id = tasklists.get("items", [{}])[0].get("id")
        
        if not tasklist_id:
            return None
        
        task = {
            "title": title,
            "notes": notes,
        }
        
        if due_date:
            task["due"] = due_date
        
        created_task = service.tasks().insert(
            tasklist=tasklist_id,
            body=task,
        ).execute()
        
        return {
            "id": created_task.get("id"),
            "title": created_task.get("title"),
            "due": created_task.get("due"),
            "status": created_task.get("status"),
        }
    
    except Exception as e:
        print(f"Error creating task for {user_id}: {str(e)}")
        return None


async def mark_task_complete(user_id: str, tasklist_id: str, task_id: str) -> bool:
    """Mark a task as complete."""
    try:
        credentials = await get_user_credentials(user_id)
        if not credentials:
            return False
        
        service = build("tasks", "v1", credentials=credentials)
        service.tasks().update(
            tasklist=tasklist_id,
            task=task_id,
            body={"status": "completed"},
        ).execute()
        
        return True
    
    except Exception:
        return False
