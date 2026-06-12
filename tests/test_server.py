import pytest
from fastapi.testclient import TestClient
from unittest.mock import patch, MagicMock
from sample_app.main import app
from mcp_server.openapi_parser import OpenAPIParser


# ─── Sample App Tests ─────────────────────────────────────────────────────────

client = TestClient(app)


def test_root_health_check():
    """Verify the API is running and returns correct status."""
    response = client.get("/")
    assert response.status_code == 200
    assert response.json()["status"] == "running"


def test_get_all_tasks():
    """Should return all tasks in a dict."""
    response = client.get("/tasks")
    assert response.status_code == 200
    assert "tasks" in response.json()


def test_get_task_by_id():
    """Should return correct task for valid ID."""
    response = client.get("/tasks/1")
    assert response.status_code == 200
    assert response.json()["title"] == "Setup project"


def test_get_task_not_found():
    """Should return 404 for non-existent task."""
    response = client.get("/tasks/9999")
    assert response.status_code == 404
    assert response.json()["detail"] == "Task not found"


def test_create_task():
    """Should create a new task and return it with an ID."""
    payload = {
        "title": "New Task",
        "description": "Test task",
        "completed": False,
        "priority": "high"
    }
    response = client.post("/tasks", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert data["task"]["title"] == "New Task"


def test_update_task():
    """Should update existing task and return updated data."""
    payload = {
        "title": "Updated Task",
        "description": "Updated",
        "completed": True,
        "priority": "low"
    }
    response = client.put("/tasks/1", json=payload)
    assert response.status_code == 200
    assert response.json()["task"]["title"] == "Updated Task"


def test_update_task_not_found():
    """Should return 404 when updating non-existent task."""
    payload = {
        "title": "Ghost Task",
        "description": "",
        "completed": False,
        "priority": "low"
    }
    response = client.put("/tasks/9999", json=payload)
    assert response.status_code == 404


def test_delete_task():
    """Should delete task and return deleted data."""
    response = client.delete("/tasks/2")
    assert response.status_code == 200
    assert "message" in response.json()


def test_delete_task_not_found():
    """Should return 404 when deleting non-existent task."""
    response = client.delete("/tasks/9999")
    assert response.status_code == 404


def test_get_tasks_filter_completed():
    """Should filter tasks by completed status."""
    response = client.get("/tasks?completed=true")
    assert response.status_code == 200
    tasks = response.json()["tasks"]
    for task in tasks.values():
        assert task["completed"] is True


def test_get_all_users():
    """Should return all users."""
    response = client.get("/users")
    assert response.status_code == 200
    assert "users" in response.json()


def test_get_user_by_id():
    """Should return correct user for valid ID."""
    response = client.get("/users/1")
    assert response.status_code == 200
    assert response.json()["name"] == "Vivek Kumar"


def test_get_user_not_found():
    """Should return 404 for non-existent user."""
    response = client.get("/users/9999")
    assert response.status_code == 404


def test_create_user():
    """Should create a new user and return it with an ID."""
    payload = {
        "name": "Test User",
        "email": "test@example.com",
        "role": "developer"
    }
    response = client.post("/users", json=payload)
    assert response.status_code == 200
    data = response.json()
    assert "id" in data
    assert data["user"]["name"] == "Test User"


# ─── OpenAPI Parser Tests ──────────────────────────────────────────────────────

def test_openapi_parser_fetch_spec():
    """Parser should fetch and store spec from running app."""
    # We use TestClient to serve the app and mock httpx
    # to return the app's openapi.json
    openapi_response = client.get("/openapi.json")
    spec = openapi_response.json()

    parser = OpenAPIParser("http://localhost:8000")

    with patch("mcp_server.openapi_parser.httpx.get") as mock_get:
        mock_response = MagicMock()
        mock_response.json.return_value = spec
        mock_response.raise_for_status.return_value = None
        mock_get.return_value = mock_response

        result = parser.fetch_spec()
        assert "paths" in result
        assert "info" in result


def test_openapi_parser_extract_endpoints():
    """Parser should extract correct number of endpoints."""
    openapi_response = client.get("/openapi.json")
    spec = openapi_response.json()

    parser = OpenAPIParser("http://localhost:8000")
    parser.spec = spec

    endpoints = parser.extract_endpoints()
    assert len(endpoints) > 0

    # Verify endpoint structure
    for ep in endpoints:
        assert "tool_name" in ep
        assert "method" in ep
        assert "path" in ep
        assert "path_params" in ep
        assert "query_params" in ep


def test_openapi_parser_build_tool_name():
    """Tool names should be valid Python identifiers."""
    parser = OpenAPIParser("http://localhost:8000")

    assert parser._build_tool_name("get", "/tasks") == "get_tasks"
    assert parser._build_tool_name("get", "/tasks/{task_id}") == "get_tasks_task_id"
    assert parser._build_tool_name("post", "/users") == "post_users"
    assert parser._build_tool_name("delete", "/tasks/{task_id}") == "delete_tasks_task_id"


def test_openapi_parser_connection_error():
    """Parser should raise ConnectionError for unreachable URL."""
    import httpx as httpx_lib
    parser = OpenAPIParser("http://localhost:9999")

    with patch("mcp_server.openapi_parser.httpx.get") as mock_get:
        mock_get.side_effect = httpx_lib.ConnectError("Connection refused")
        with pytest.raises(ConnectionError):
            parser.fetch_spec()


def test_openapi_parser_get_api_info():
    """Parser should extract API metadata correctly."""
    parser = OpenAPIParser("http://localhost:8000")
    parser.spec = {
        "info": {
            "title": "Task Manager API",
            "version": "1.0.0",
            "description": "A test API"
        }
    }
    info = parser.get_api_info()
    assert info["title"] == "Task Manager API"
    assert info["version"] == "1.0.0"