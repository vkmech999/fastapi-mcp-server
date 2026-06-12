import os
import httpx
from dotenv import load_dotenv
from mcp.server.fastmcp import FastMCP
from mcp_server.openapi_parser import OpenAPIParser

load_dotenv()

mcp = FastMCP("fastapi-mcp-server")

# Auth configuration from environment variables
# Supports three common auth patterns used in enterprise APIs
AUTH_TYPE = os.getenv("AUTH_TYPE", "none")        # none | bearer | api_key | basic
AUTH_TOKEN = os.getenv("AUTH_TOKEN", "")           # Bearer token or API key value
AUTH_HEADER = os.getenv("AUTH_HEADER", "Authorization")  # Header name for API key
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "")     # For basic auth
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "")     # For basic auth


def build_auth_headers() -> dict:
    """
    Builds authentication headers based on environment config.
    Called once per request so token rotation works automatically.

    Three patterns covered:
    1. Bearer token - most common for JWT/OAuth2 APIs
    2. API Key - common for third-party APIs (OpenAI, Stripe etc)
    3. Basic auth - older enterprise systems
    """
    if AUTH_TYPE == "bearer":
        return {"Authorization": f"Bearer {AUTH_TOKEN}"}

    elif AUTH_TYPE == "api_key":
        # Some APIs use X-API-Key, others use custom headers
        # AUTH_HEADER env var controls which header name to use
        return {AUTH_HEADER: AUTH_TOKEN}

    elif AUTH_TYPE == "basic":
        import base64
        credentials = base64.b64encode(
            f"{AUTH_USERNAME}:{AUTH_PASSWORD}".encode()
        ).decode()
        return {"Authorization": f"Basic {credentials}"}

    return {}  # AUTH_TYPE == "none"


def build_mcp_server(base_url: str) -> None:
    """
    Fetches OpenAPI spec from the target FastAPI app and dynamically
    registers one MCP tool per endpoint. This runs at server startup.
    """
    parser = OpenAPIParser(base_url)

    try:
        parser.fetch_spec()
    except ConnectionError as e:
        print(f"❌ {e}")
        return

    info = parser.get_api_info()
    print(f"✅ Connected to: {info['title']} v{info['version']}")
    print(f"📍 Base URL: {info['base_url']}")

    endpoints = parser.extract_endpoints()
    print(f"🔧 Registering {len(endpoints)} MCP tools...\n")

    for endpoint in endpoints:
        register_tool(endpoint, base_url)
        print(f"  ✓ {endpoint['tool_name']} [{endpoint['method']}] {endpoint['path']}")

    print(f"\n🚀 fastapi-mcp-server ready with {len(endpoints)} tools!")


def register_tool(endpoint: dict, base_url: str) -> None:
    """
    Dynamically creates and registers a single MCP tool for one endpoint.
    Uses explicit parameter descriptions so Claude knows exactly what to pass.
    """

    def make_tool(ep: dict, url: str):
        # Build detailed description listing every parameter explicitly
        description = f"{ep['summary']}\nMethod: {ep['method']} {ep['path']}\n\nParameters:\n"

        if ep["path_params"]:
            for p in ep["path_params"]:
                description += f"- {p['name']} ({p['type']}, required): path parameter\n"

        if ep["query_params"]:
            for p in ep["query_params"]:
                req = "required" if p["required"] else "optional"
                description += f"- {p['name']} ({p['type']}, {req}): query parameter\n"

        if ep["has_request_body"] and ep["request_body_schema"]:
            schema = ep["request_body_schema"]
            properties = schema.get("properties", {})
            required_fields = schema.get("required", [])
            description += "- Request body fields (pass each as a direct argument):\n"
            for field_name, field_info in properties.items():
                field_type = field_info.get("type", "any")
                req = "required" if field_name in required_fields else "optional"
                description += f"  * {field_name} ({field_type}, {req})\n"

        @mcp.tool(name=ep["tool_name"], description=description)
        def tool_func(params: str = "{}") -> str:
            """
            Accept all parameters as a JSON string.
            Example: {"title": "My task", "priority": "high"}
            For endpoints with path params include them too:
            {"task_id": 2, "title": "Updated", "completed": true}
            """
            import json
            try:
                # Parse the JSON string Claude passes
                parsed = json.loads(params) if isinstance(params, str) else params
            except json.JSONDecodeError:
                # If not valid JSON try to use as-is
                parsed = {}
            return execute_request(ep, url, parsed)

        return tool_func

    make_tool(endpoint, base_url)


def execute_request(endpoint: dict, base_url: str, kwargs: dict) -> str:
    """
    Makes the actual HTTP request to the target FastAPI app.
    Handles path params, query params, and request body separately.
    Returns the response as a formatted string for Claude to read.
    """
    # Debug: log what Claude actually passes
    print(f"DEBUG tool={endpoint['tool_name']} kwargs={kwargs}", file=__import__('sys').stderr)
    # Start with the path template
    path = endpoint["path"]

    # Replace path parameters in the URL
    # e.g. /tasks/{task_id} + {task_id: 5} → /tasks/5
    for param in endpoint["path_params"]:
        name = param["name"]
        if name in kwargs:
            path = path.replace(f"{{{name}}}", str(kwargs[name]))

    full_url = f"{base_url}{path}"

    # Collect query parameters separately
    query_params = {}
    for param in endpoint["query_params"]:
        name = param["name"]
        if name in kwargs:
            query_params[name] = kwargs[name]

    # Collect request body if this endpoint expects one
    # Claude may pass body fields directly as kwargs OR as a nested "body" dict
    # We handle both cases defensively
    body = None
    if endpoint["has_request_body"]:
        if "body" in kwargs:
            # Claude passed body as a nested dict
            body = kwargs["body"]
        else:
            # Claude passed body fields directly as kwargs
            # Filter out path and query param names to get body fields only
            path_param_names = {p["name"] for p in endpoint["path_params"]}
            query_param_names = {p["name"] for p in endpoint["query_params"]}
            exclude = path_param_names | query_param_names
            body = {k: v for k, v in kwargs.items() if k not in exclude}
            if not body:
                body = None

    try:
        # Build auth headers fresh per request
        auth_headers = build_auth_headers()
        
        with httpx.Client(timeout=30.0) as client:
            response = client.request(
                method=endpoint["method"],
                url=full_url,
                params=query_params if query_params else None,
                json=body,
                headers=auth_headers
            )

        # Format response for Claude
        status = response.status_code
        try:
            data = response.json()
        except Exception:
            data = response.text

        return (
            f"Status: {status}\n"
            f"URL: {full_url}\n"
            f"Response: {data}"
        )

    except httpx.ConnectError:
        return f"❌ Could not connect to {full_url}. Is the API running?"
    except Exception as e:
        return f"❌ Request failed: {str(e)}"


@mcp.tool()
def list_api_endpoints() -> str:
    """
    Lists all available API endpoints that have been registered as MCP tools.
    Use this to discover what operations are available before calling them.
    """
    parser = OpenAPIParser(os.getenv("TARGET_API_URL", "http://localhost:8000"))
    try:
        parser.fetch_spec()
    except ConnectionError as e:
        return str(e)

    info = parser.get_api_info()
    endpoints = parser.extract_endpoints()

    result = f"API: {info['title']} v{info['version']}\n"
    result += f"Base URL: {info['base_url']}\n\n"
    result += f"Available endpoints ({len(endpoints)}):\n\n"

    for ep in endpoints:
        result += f"[{ep['method']}] {ep['path']}\n"
        result += f"  Tool: {ep['tool_name']}\n"
        result += f"  Summary: {ep['summary']}\n\n"

    return result


if __name__ == "__main__":
    target_url = os.getenv("TARGET_API_URL", "http://localhost:8000")
    print(f"🔍 Connecting to FastAPI app at {target_url}...")
    build_mcp_server(target_url)
    mcp.run()