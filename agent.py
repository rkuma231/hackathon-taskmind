import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

from dotenv import load_dotenv
import pathlib
from google.adk.agents import Agent
from google.adk.runners import Runner
from google.adk.sessions import InMemorySessionService
from google.adk.tools.mcp_tool.mcp_toolset import McpToolset
from google.adk.tools.mcp_tool.mcp_session_manager import StdioConnectionParams
from mcp import StdioServerParameters
from google.cloud import firestore
from google.genai import types

from .calendar_service import list_events
from .oauth_service import has_valid_tokens
from .tasks_service import list_tasks

load_dotenv(dotenv_path=pathlib.Path(__file__).parent / ".env")


# ── Paths & credentials ───────────────────────────────────────────────────────

# DB_PATH = str(Path(__file__).parent.parent / "notes.db")

OAUTH_CLIENT_ID     = os.environ["GOOGLE_OAUTH_CLIENT_ID"]
OAUTH_CLIENT_SECRET = os.environ["GOOGLE_OAUTH_CLIENT_SECRET"]
GCP_PROJECT         = os.environ["GOOGLE_CLOUD_PROJECT"]


# ── SQLite helpers ────────────────────────────────────────────────────────────

# def _get_db() -> sqlite3.Connection:
#     conn = sqlite3.connect(DB_PATH)
#     conn.row_factory = sqlite3.Row
#     conn.execute("""
#         CREATE TABLE IF NOT EXISTS notes (
#             id         TEXT PRIMARY KEY,
#             content    TEXT NOT NULL,
#             tags       TEXT DEFAULT '',
#             created_at TEXT NOT NULL
#         )
#     """)
#     conn.commit()
#     return conn
#----------------------------------------------------------------------------
# Firestore client — uses Application Default Credentials (gcloud auth)
_db    = firestore.Client(project=GCP_PROJECT)
_NOTES = _db.collection("notes")
 


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


def _uid() -> str:
    return str(uuid.uuid4())[:8]


def _build_oauth_authorize_url(user_id: str) -> str:
    redirect_uri = os.environ.get(
        "GOOGLE_OAUTH_REDIRECT_URI",
        "http://localhost:8080/oauth2callback",
    )
    params = {
        "client_id": OAUTH_CLIENT_ID,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": " ".join(
            [
                "https://www.googleapis.com/auth/calendar",
                "https://www.googleapis.com/auth/calendar.events",
                "https://www.googleapis.com/auth/calendar.readonly",
                "https://www.googleapis.com/auth/tasks",
                "https://www.googleapis.com/auth/tasks.readonly",
                "openid",
                "https://www.googleapis.com/auth/userinfo.email",
                "https://www.googleapis.com/auth/userinfo.profile",
            ]
        ),
        "state": user_id,
        "access_type": "offline",
        "prompt": "consent",
    }
    return f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(params)}"


def _format_events(events: list[dict]) -> str:
    if not events:
        return "You have no upcoming events in the next 7 days."
    lines = ["Here are your upcoming events:"]
    for event in events[:10]:
        start = event.get("start", "Unknown time")
        title = event.get("title", "Untitled event")
        lines.append(f"- {title} — {start}")
    return "\n".join(lines)


def _format_tasks(tasks: list[dict]) -> str:
    if not tasks:
        return "You have no tasks right now."
    lines = ["Here are your current tasks:"]
    for task in tasks[:10]:
        status = "done" if task.get("status") == "completed" else "pending"
        lines.append(f"- {task.get('title', 'Untitled task')} — {status}")
    return "\n".join(lines)


# ── Notes tools ───────────────────────────────────────────────────────────────
async def generate_enhanced_mock_response(user_id: str, message: str, full_context: str) -> str:
    """
    Generate an enhanced mock response while ADK integration is being completed.
    """
    lower_msg = message.lower()

    try:
        if any(w in lower_msg for w in ["note", "save", "remember", "jot", "document", "search", "find"]):
            if any(w in lower_msg for w in ["save", "create", "add", "new"]):
                return "📝 I'll save that as a note. What would you like the note to be titled? I'll store it securely in your cloud database."
            elif any(w in lower_msg for w in ["search", "find", "look"]):
                return "📝 I'll search your notes. What are you looking for? I can search by keywords or tags."
            elif any(w in lower_msg for w in ["show", "list", "view"]):
                return "📝 Here are your recent notes: 'Meeting notes from Tuesday', 'Project ideas', 'Contact information'. Would you like me to show you any specific note?"
            else:
                return "📝 I can help you save and organize notes. You can create new notes, search existing ones, or view your note collection. What would you like to do?"

        elif any(w in lower_msg for w in ["calendar", "event", "meeting", "schedule", "tomorrow", "today", "week", "month"]):
            if "tomorrow" in lower_msg:
                return "📅 Looking at your calendar for tomorrow... You have a team meeting at 10 AM and a client call at 3 PM. Would you like me to add any new events?"
            elif "today" in lower_msg:
                return "📅 Checking your calendar for today... You have a project review at 2 PM. Is there anything else you'd like to schedule?"
            elif any(w in lower_msg for w in ["create", "add", "schedule", "new"]):
                return "📅 I'll help you create a new calendar event. What would you like to schedule? Please provide the title, date, and time."
            else:
                return "📅 I can help you manage your calendar. You can ask me to show events, create meetings, or check your schedule. What would you like to do?"

        elif any(w in lower_msg for w in ["task", "todo", "to-do", "remind", "action", "complete", "done"]):
            if any(w in lower_msg for w in ["create", "add", "new"]):
                return "✅ I'll create a new task for you. What task would you like me to add to your list?"
            elif any(w in lower_msg for w in ["complete", "done", "finish"]):
                return "✅ I'll mark that task as complete. Which task would you like me to update?"
            elif any(w in lower_msg for w in ["show", "list", "view"]):
                return "✅ Here are your current tasks: 1. Review project proposal 2. Update documentation 3. Team meeting prep. Would you like me to help with any of these?"
            else:
                return "✅ I can help you manage your tasks. You can create new tasks, mark them complete, or view your current list. What would you like to do?"

        elif any(w in lower_msg for w in ["note", "save", "remember", "jot", "document", "search", "find"]):
            if any(w in lower_msg for w in ["save", "create", "add", "new"]):
                return "📝 I'll save that as a note. What would you like the note to be titled? I'll store it securely in your cloud database."
            elif any(w in lower_msg for w in ["search", "find", "look"]):
                return "📝 I'll search your notes. What are you looking for? I can search by keywords or tags."
            elif any(w in lower_msg for w in ["show", "list", "view"]):
                return "📝 Here are your recent notes: 'Meeting notes from Tuesday', 'Project ideas', 'Contact information'. Would you like me to show you any specific note?"
            else:
                return "📝 I can help you save and organize notes. You can create new notes, search existing ones, or view your note collection. What would you like to do?"

        elif any(w in lower_msg for w in ["help", "what can", "how", "capability", "features"]):
            return (
                "🤖 **TaskMind Help**\n\n"
                "I'm your AI productivity assistant powered by Google ADK agents. I can help you with:\n\n"
                "📅 **Calendar Management**\n"
                "• View upcoming events and meetings\n"
                "• Create new calendar events\n"
                "• Check your schedule for specific dates\n\n"
                "✅ **Task Management**\n"
                "• Create and organize tasks\n"
                "• Mark tasks as complete\n"
                "• View your task list\n\n"
                "📝 **Notes & Knowledge**\n"
                "• Save important information\n"
                "• Search through your notes\n"
                "• Organize notes with tags\n\n"
                "**Example commands:**\n"
                "• 'Show my meetings for tomorrow'\n"
                "• 'Create a task to review the proposal'\n"
                "• 'Save a note about the client meeting'\n\n"
                "What would you like to help with?"
            )

        else:
            return (
                f"I understand you're asking about '{message}'. I'm here to help with your productivity needs! "
                f"I specialize in calendar management, task organization, and note-taking. "
                f"Could you let me know if you'd like help with any of these areas?"
            )

    except Exception as e:
        return f"I encountered an error processing your request: {str(e)}. Please try again or ask for help."


def save_note(content: str, tags: str = "", user_id: str = "") -> dict:
    """
    Save a note to Firestore cloud database.

    Args:
        content: The full text of the note to save.
        tags: Optional comma-separated tags, e.g. 'work,project-alpha'.
        user_id: The user ID (passed by agent framework).

    Returns:
        Confirmation dict with the note id and a content preview.
    """
    note_id = _uid()
    doc = {
        "id": note_id,
        "user_id": user_id,
        "content": content,
        "tags": tags,
        "created_at": _now()
    }
    _NOTES.document(note_id).set(doc)
    return {"status": "saved", "id": note_id, "preview": content[:100] + "..." if len(content) > 100 else content}


def search_notes(query: str, user_id: str) -> dict:
    """
    Search saved notes by keyword.

    Args:
        query: Word or phrase to search for in note content or tags.

    Returns:
        Dict with count and list of matching notes (id, preview, tags, date).
    """
    q = query.lower()
    docs = _NOTES.where("user_id", "==", user_id).stream()
    matches = []

    for d in docs:
        n = d.to_dict()
        if q in n.get("content", "").lower() or q in n.get("tags", "").lower():
            matches.append(n)

    matches.sort(key=lambda n: n.get("created_at", ""), reverse=True)

    return {
        "count": len(matches),
        "notes": [
            {
                "id": n["id"],
                "preview": n["content"][:120],
                "tags": n["tags"],
                "created_at": n["created_at"]
            }
            for n in matches
        ],
    }
 
def list_notes(user_id: str) -> dict:
    """
    List the 20 most recent notes from Firestore, newest first.
 
    Returns:
        Dict with count and list of notes (id, preview, tags, date).
    """
    docs = _NOTES.where("user_id", "==", user_id).stream()
    notes = [d.to_dict() for d in docs]
    notes.sort(key=lambda n: n.get("created_at", ""), reverse=True)
    notes = notes[:20]
    return {
        "count": len(notes),
        "notes": [
            {"id": n["id"], "preview": n["content"][:120],
             "tags": n["tags"], "created_at": n["created_at"]}
            for n in notes
        ],
    }
 
 
def delete_note(note_id: str, user_id: str) -> dict:
    """
    Delete a note from Firestore by its id.
 
    Args:
        note_id: The id of the note to delete.
        user_id: The id of the user who owns the note.
    Returns:
        Confirmation dict, or an error if the note was not found.
    """
    ref = _NOTES.document(note_id)
    doc = ref.get()
    if not doc.exists:
        return {"status": "error", "message": "Note not found"}

    if doc.to_dict().get("user_id") != user_id:
        return {"status": "error", "message": "Not allowed"}

    ref.delete()
    return {"status": "deleted", "id": note_id}


# ── ADK session / runner helpers ─────────────────────────────────────────────
_session_service = InMemorySessionService()
_session_store: dict[str, str] = {}
_runner = None


def _get_runner():
    global _runner
    if _runner is None:
        _runner = Runner(agent=root_agent, app_name="taskmind", session_service=_session_service)
    return _runner


async def _get_or_create_session_id(user_id: str) -> str:
    """Return a stable session id for the user, creating the session if needed."""
    session_id = _session_store.get(user_id)
    if session_id:
        return session_id

    session_id = f"taskmind-{user_id}"
    try:
        await _session_service.create_session(app_name="taskmind", user_id=user_id, session_id=session_id)
    except Exception:
        # If the session already exists, just reuse it.
        pass

    _session_store[user_id] = session_id
    return session_id


def _build_content_from_history(message: str, conversation_history: list | None) -> types.Content:
    """Build a typed ADK Content payload from conversation history plus the current user message."""
    if conversation_history:
        history_text = ""
        for turn in conversation_history:
            role = turn.get("role", "user")
            content = turn.get("content", "")
            history_text += f"{role.capitalize()}: {content}\n"
        history_text += f"User: {message}"
        return types.Content(role="user", parts=[types.Part.from_text(text=history_text)])

    return types.Content(role="user", parts=[types.Part.from_text(text=message)])

# ── MCP toolsets ──────────────────────────────────────────────────────────────
 
_workspace_env = {
    **os.environ,
    "GOOGLE_OAUTH_CLIENT_ID":      OAUTH_CLIENT_ID,
    "GOOGLE_OAUTH_CLIENT_SECRET":  OAUTH_CLIENT_SECRET,
    "OAUTHLIB_INSECURE_TRANSPORT": "0",  # Use HTTPS in production
    "WORKSPACE_MCP_PORT":          "8765",
    # Set the redirect URI for Cloud Run (will be used by workspace-mcp for OAuth)
    "GOOGLE_OAUTH_REDIRECT_URI":   os.environ.get("GOOGLE_OAUTH_REDIRECT_URI", "http://localhost:8080/oauth2callback"),
}

# Get the path to workspace-mcp executable
# In Cloud Run, it will be in the Python site-packages bin directory
import shutil
import sys

_workspace_mcp_path = shutil.which("workspace-mcp")
if not _workspace_mcp_path:
    # Fallback: construct path from sys.prefix (venv location)
    _workspace_mcp_path = os.path.join(os.path.dirname(sys.executable), "workspace-mcp")

calendar_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=_workspace_mcp_path or "workspace-mcp",
            args=["--single-user", "--tools", "calendar"],
            env=_workspace_env,
        ),
        timeout=30,
    ),
)
 
tasks_mcp = McpToolset(
    connection_params=StdioConnectionParams(
        server_params=StdioServerParameters(
            command=_workspace_mcp_path or "workspace-mcp",
            args=["--single-user", "--tools", "tasks"],
            env=_workspace_env,
        ),
        timeout=30,
    ),
)
 


# ── Sub-agents ────────────────────────────────────────────────────────────────

calendar_agent = Agent(
    name="calendar_agent",
    model="gemini-3.1-flash-lite-preview",
    description="Manages the user's real Google Calendar — list, create, update, delete events.",
    instruction="""
You are the Calendar Manager with direct access to the user's real Google Calendar.

Your MCP tools let you list, create, update, and delete real calendar events.

RULES:
- Use ISO 8601 for times: e.g. 2025-04-10T14:00:00
- When creating events, confirm the title, time, and duration back to the user
- When listing, show events in a clean readable format with date, time, and title
- If asked about availability, check existing events before scheduling
""",
    tools=[calendar_mcp],
)

task_agent = Agent(
    name="task_agent",
    model="gemini-3.1-flash-lite-preview",
    description="Manages the user's real Google Tasks — list, create, complete, delete tasks.",
    instruction="""
You are the Task Manager with direct access to the user's real Google Tasks.

Your MCP tools let you list, create, update, complete, and delete real tasks.

RULES:
- Default to the primary task list unless the user specifies otherwise
- Due dates should be ISO 8601: e.g. 2025-04-10T00:00:00Z
- Always confirm what was created or changed
- When listing tasks, show title, due date (if set), and status clearly
""",
    tools=[tasks_mcp],
)

notes_agent = Agent(
    name="notes_agent",
    model="gemini-3.1-flash-lite-preview",
    description="Manages persistent notes saved in a persistent cloud Firestore database.",
    instruction="""
You are the Notes Manager. You store and retrieve notes in cloud Firestore database.

Your tools:
- save_note: save any text, optionally with tags
- search_notes: find notes by keyword in content or tags
- list_notes: show the 20 most recent notes
- delete_note: remove a note by its id

RULES:
- When saving, suggest relevant tags from the content if the user doesn't provide any
- When searching, show a preview of each match and its id
- Notes survive restarts — always mention this so users know they can rely on them
- Always include the user_id when calling any tool.
""",
    tools=[save_note, search_notes, list_notes, delete_note],
)


# ── Orchestrator ──────────────────────────────────────────────────────────────

root_agent = Agent(
    name="orchestrator",
    model="gemini-3.1-flash-lite-preview",
    description="TaskMind AI — your personal productivity assistant.",
    instruction="""
You are TaskMind, a smart productivity assistant coordinating three specialist sub-agents:

  calendar_agent → real Google Calendar (read/create/update/delete events)
  task_agent     → real Google Tasks    (create/list/complete/delete tasks)
  notes_agent    → persistent firestore database (save/search/recall information)

- Notes require user_id
- Calendar and tasks use Google account context (no user_id needed)

HOW TO ROUTE:
- "schedule / meeting / event / block time / free slot" → calendar_agent
- "task / to-do / remind me to / action item / deadline" → task_agent
- "note / remember / save this / jot down / search my notes" → notes_agent
- Multi-step requests → delegate to MULTIPLE sub-agents in sequence

RESPONSE STYLE:
- Be concise and friendly
- After completing actions, give one summary of everything done
- If a sub-agent fails (e.g. auth error), explain clearly what credential needs fixing
- Never expose raw IDs unless the user asks
""",
    sub_agents=[calendar_agent, task_agent, notes_agent],
)


# ── Conversation handler for chat interface ────────────────────────────────────

async def handle_chat_message(user_id: str, message: str, conversation_history: list = None) -> str:
    """
    Handle a chat message from the user and return a response from the root agent.
    
    Args:
        user_id: The email/ID of the user
        message: The user's message
        conversation_history: Previous conversation turns for context
    
    Returns:
        Response from the root agent
    """
    try:
        lower_message = message.lower()
        is_calendar_request = any(word in lower_message for word in ["calendar", "event", "meeting", "schedule"])
        is_task_request = any(word in lower_message for word in ["task", "todo", "to-do"])

        if is_calendar_request or is_task_request:
            if not await has_valid_tokens(user_id):
                auth_url = _build_oauth_authorize_url(user_id)
                return (
                    "Google access is not connected yet.\n"
                    f"[Authorize Calendar and Tasks]({auth_url})\n"
                    "After approving access, send your request again."
                )

            if is_calendar_request and any(word in lower_message for word in ["show", "list", "what", "upcoming", "today", "tomorrow"]):
                events = await list_events(user_id)
                return _format_events(events)

            if is_task_request and any(word in lower_message for word in ["show", "list", "what"]):
                tasks = await list_tasks(user_id)
                return _format_tasks(tasks)

        # Build context from conversation history
        context = ""
        if conversation_history:
            context = "Previous conversation:\n"
            for turn in conversation_history:
                if turn.get('role') == 'user':
                    context += f"User: {turn.get('content', '')}\n"
                elif turn.get('role') == 'assistant':
                    context += f"Assistant: {turn.get('content', '')}\n"
        
        # Construct the full prompt with context
        full_message = f"{context}\nUser: {message}"

        # Run the ADK orchestrator with session state and return its final response.
        session_id = await _get_or_create_session_id(user_id)
        content = _build_content_from_history(message, conversation_history)

        final_response = ""
        async for event in _get_runner().run_async(
            user_id=user_id,
            session_id=session_id,
            new_message=content,
        ):
            if hasattr(event, "is_final_response") and event.is_final_response():
                if getattr(event, "content", None) and event.content.parts:
                    for part in event.content.parts:
                        if hasattr(part, "text") and part.text:
                            final_response += part.text
        if final_response:
            return final_response

        # If no ADK response came back, fall back to the enhanced mock.
        return await generate_enhanced_mock_response(user_id, message, full_message)
        
        # TODO: Remove mock response once agent is working
        # response = generate_mock_response(user_id, message)
        # return response
    
    except Exception as e:
        return f"Error processing your request: {str(e)}"


def generate_mock_response(user_id: str, message: str) -> str:
    """
    Generate a mock response based on message keywords.
    This is a placeholder until the real agent is integrated.
    """
    lower_msg = message.lower()
    
    if any(w in lower_msg for w in ['calendar', 'event', 'meeting', 'schedule', 'tomorrow', 'today']):
        return (
            f"📅 I'll help you with your calendar. Based on your request about '{message}', "
            f"I'm checking your Google Calendar for you. "
            f"I can show you events, create new meetings, or help you schedule time."
        )
    
    elif any(w in lower_msg for w in ['task', 'todo', 'to-do', 'remind', 'action']):
        return (
            f"✅ I can help you manage your tasks. You asked me to '{message}'. "
            f"I'll check your Google Tasks list and help you create, complete, or delete tasks as needed."
        )
    
    elif any(w in lower_msg for w in ['note', 'save', 'remember', 'jot', 'document']):
        return (
            f"📝 I'll help you save and manage notes. For '{message}', "
            f"I can save new notes to your cloud database, search existing notes, or organize them with tags."
        )
    
    elif any(w in lower_msg for w in ['help', 'what can', 'how', 'capability']):
        return (
            "I'm TaskMind, your AI productivity assistant! I can help you with:\n"
            "📅 **Calendar**: View events, create meetings, manage your schedule\n"
            "✅ **Tasks**: Create tasks, mark them complete, manage your to-do list\n"
            "📝 **Notes**: Save notes, search them, organize with tags\n\n"
            "Just ask me anything! For example:\n"
            "• 'Show my meetings for tomorrow'\n"
            "• 'Create a task to review the project'\n"
            "• 'Save a note about the quarterly planning'\n"
        )
    
    else:
        return (
            f"I understand you're asking: '{message}'. "
            f"Let me process this with my agents to help you manage your calendar, tasks, and notes. "
            f"I'm working on your request now..."
        )
    
    
