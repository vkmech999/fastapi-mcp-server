from fastapi import FastAPI, HTTPException
from pydantic import BaseModel
from typing import Optional

app = FastAPI(
    title="Task Manager API",
    description="A simple task management API to demonstrate fastapi-mcp-server",
    version="1.0.0"
)


class Task(BaseModel):
    title: str
    description: Optional[str] = None
    completed: bool = False
    priority: Optional[str] = "medium"


class User(BaseModel):
    name: str
    email: str
    role: Optional[str] = "developer"


# In-memory stores
tasks = {
    1: {"title": "Setup project", "description": "Initialize the repo", "completed": True, "priority": "high"},
    2: {"title": "Write tests", "description": "Add pytest coverage", "completed": False, "priority": "medium"},
}
users = {
    1: {"name": "Vivek Kumar", "email": "vk.mech999@gmail.com", "role": "tech-lead"},
}


@app.get("/", summary="Health check")
def root():
    return {"status": "running", "app": "Task Manager API"}


@app.get("/tasks", summary="Get all tasks")
def get_tasks(completed: Optional[bool] = None):
    if completed is None:
        return {"tasks": tasks}
    filtered = {k: v for k, v in tasks.items() if v["completed"] == completed}
    return {"tasks": filtered}


@app.get("/tasks/{task_id}", summary="Get task by ID")
def get_task(task_id: int):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    return tasks[task_id]


@app.post("/tasks", summary="Create a new task")
def create_task(task: Task):
    new_id = max(tasks.keys()) + 1
    tasks[new_id] = task.model_dump()
    return {"id": new_id, "task": tasks[new_id]}


@app.put("/tasks/{task_id}", summary="Update a task")
def update_task(task_id: int, task: Task):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    tasks[task_id] = task.model_dump()
    return {"id": task_id, "task": tasks[task_id]}


@app.delete("/tasks/{task_id}", summary="Delete a task")
def delete_task(task_id: int):
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")
    deleted = tasks.pop(task_id)
    return {"message": "Deleted", "task": deleted}


@app.get("/users", summary="Get all users")
def get_users():
    return {"users": users}


@app.get("/users/{user_id}", summary="Get user by ID")
def get_user(user_id: int):
    if user_id not in users:
        raise HTTPException(status_code=404, detail="User not found")
    return users[user_id]


@app.post("/users", summary="Create a new user")
def create_user(user: User):
    new_id = max(users.keys()) + 1
    users[new_id] = user.model_dump()
    return {"id": new_id, "user": users[new_id]}