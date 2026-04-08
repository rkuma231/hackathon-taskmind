from fastapi import FastAPI, BackgroundTasks, HTTPException
from fastapi.responses import FileResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
import uuid
from typing import Dict, Any, List
import asyncio
from pathlib import Path

from .agent import root_agent, handle_chat_message  # Orchestrator/root agent and chat handler

app = FastAPI(title="TaskMind API", version="1.0.0")

# Enable CORS for all origins (for hackathon/demo)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# In-memory store for task results (replace with DB/Redis for production)
task_store: Dict[str, Dict[str, Any]] = {}
# In-memory store for conversation sessions
conversation_sessions: Dict[str, List[Dict[str, str]]] = {}


class TaskRequest(BaseModel):
    user_id: str
    command: str


class TaskResponse(BaseModel):
    task_id: str
    status: str
    result: Any = None


class ChatMessage(BaseModel):
    role: str
    content: str


class ChatRequest(BaseModel):
    user_id: str
    message: str
    conversation_history: List[ChatMessage] = []


class ChatResponse(BaseModel):
    response: str


async def run_agent_task(task_id: str, user_id: str, command: str):
    """Execute agent task in background."""
    try:
        # Call the orchestrator/root agent
        # result = await root_agent.run(user_id=user_id, command=command)
        # For now, simulate async work
        await asyncio.sleep(2)
        result = f"Processed '{command}' for user {user_id}"
        task_store[task_id]["status"] = "completed"
        task_store[task_id]["result"] = result
    except Exception as e:
        task_store[task_id]["status"] = "failed"
        task_store[task_id]["result"] = str(e)


@app.get("/health")
async def health_check():
    """Health check endpoint for Cloud Run."""
    return {"status": "healthy", "service": "TaskMind API"}


@app.get("/", response_class=FileResponse)
async def root_index():
    """Serve the frontend UI from the deployed container."""
    base_dir = Path(__file__).resolve().parent.parent
    return FileResponse(base_dir / "index.html")


@app.get("/index.html", response_class=FileResponse)
async def index_html():
    base_dir = Path(__file__).resolve().parent.parent
    return FileResponse(base_dir / "index.html")


@app.get("/oauth2callback")
async def oauth2_callback(code: str = None, state: str = None, error: str = None):
    """OAuth2 callback endpoint for workspace-mcp authorization."""
    if error:
        return {
            "status": "error",
            "message": f"Authorization failed: {error}",
            "details": "Please try authorizing again from the chat interface."
        }
    
    if not code:
        return {
            "status": "error",
            "message": "No authorization code received",
            "details": "Please try authorizing again from the chat interface."
        }

    from .oauth_service import exchange_code_for_tokens

    user_id = state or "default_user"
    token_result = await exchange_code_for_tokens(code, user_id)

    if not token_result.get("success"):
        return {
            "status": "error",
            "message": "Authorization code received, but token exchange failed",
            "details": token_result.get("error", "Unknown token exchange error"),
        }

    return {
        "status": "success",
        "message": "Authorization successful!",
        "details": "Google Calendar and Tasks access has been connected. You can return to the chat and try again.",
    }


@app.post("/submit-task", response_model=TaskResponse)
async def submit_task(request: TaskRequest, background_tasks: BackgroundTasks):
    """Submit a task to the orchestrator agent for processing."""
    task_id = str(uuid.uuid4())
    task_store[task_id] = {"status": "pending", "result": None}
    background_tasks.add_task(run_agent_task, task_id, request.user_id, request.command)
    return TaskResponse(task_id=task_id, status="pending")


@app.get("/task-status/{task_id}", response_model=TaskResponse)
async def get_task_status(task_id: str):
    """Get the status and result of a submitted task."""
    task = task_store.get(task_id)
    if not task:
        raise HTTPException(status_code=404, detail="Task not found")
    return TaskResponse(task_id=task_id, status=task["status"], result=task["result"])


@app.post("/chat", response_model=ChatResponse)
async def chat(request: ChatRequest):
    """
    Chat endpoint for conversational interaction with the agent.
    Accepts multi-turn conversation history and maintains context.
    """
    user_id = request.user_id
    message = request.message
    
    # Initialize conversation session if needed
    if user_id not in conversation_sessions:
        conversation_sessions[user_id] = []
    
    # Build conversation context
    conversation = conversation_sessions[user_id]
    
    try:
        # Process the message with the root agent
        # For now, simulate agent response - TODO: integrate actual ADK agent
        response = await process_agent_message(user_id, message, conversation)
        
        # Store conversation in session
        conversation.append({"role": "user", "content": message})
        conversation.append({"role": "assistant", "content": response})
        
        # Keep only last 20 messages to avoid memory bloat
        if len(conversation) > 40:
            conversation_sessions[user_id] = conversation[-40:]
        
        return ChatResponse(response=response)
    
    except Exception as e:
        return ChatResponse(response=f"Error processing message: {str(e)}")


async def process_agent_message(user_id: str, message: str, conversation: List[Dict[str, str]]) -> str:
    """
    Process a message through the ADK agent system.
    This function integrates with your root_agent.
    """
    # Call the conversational agent handler from agent.py
    response = await handle_chat_message(user_id, message, conversation)
    return response


# For Cloud Run: Entrypoint
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8080, reload=True)
