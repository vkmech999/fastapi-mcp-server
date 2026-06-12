import httpx
from typing import Any


class OpenAPIParser:
    """
    Parses an OpenAPI 3.x spec from a running FastAPI app.
    Extracts all endpoints into clean Python dicts that server.py
    uses to dynamically create MCP tools.
    """

    def __init__(self, base_url: str):
        # base_url is the root URL of the target FastAPI app
        # e.g. "http://localhost:8000"
        self.base_url = base_url.rstrip("/")
        self.spec: dict = {}

    def fetch_spec(self) -> dict:
        """
        Fetches the OpenAPI JSON spec from the running FastAPI app.
        FastAPI auto-generates this at /openapi.json — no extra work needed.
        """
        url = f"{self.base_url}/openapi.json"
        try:
            response = httpx.get(url, timeout=10.0)
            response.raise_for_status()
            self.spec = response.json()
            return self.spec
        except httpx.ConnectError:
            raise ConnectionError(
                f"Could not connect to FastAPI app at {url}. "
                f"Make sure the app is running."
            )
        except httpx.HTTPStatusError as e:
            raise ValueError(f"Failed to fetch OpenAPI spec: {e}")

    def get_api_info(self) -> dict:
        """Extract basic API metadata from the spec."""
        info = self.spec.get("info", {})
        return {
            "title": info.get("title", "Unknown API"),
            "version": info.get("version", "unknown"),
            "description": info.get("description", ""),
            "base_url": self.base_url,
        }

    def extract_endpoints(self) -> list[dict]:
        """
        Extracts every endpoint from the OpenAPI spec into a clean list.

        Each endpoint dict contains everything needed to:
        1. Create an MCP tool (name, description, parameters)
        2. Make the actual HTTP request (method, path, param locations)

        Returns list of dicts like:
        {
            "tool_name": "get_tasks",
            "method": "GET",
            "path": "/tasks",
            "summary": "Get all tasks",
            "description": "...",
            "path_params": [...],
            "query_params": [...],
            "has_request_body": True/False,
            "request_body_schema": {...} or None
        }
        """
        endpoints = []
        paths = self.spec.get("paths", {})

        for path, path_item in paths.items():
            for method, operation in path_item.items():
                # OpenAPI path items can have non-method keys like
                # "summary", "parameters" — skip those
                if method not in ["get", "post", "put", "delete", "patch"]:
                    continue

                # Build a clean tool name from method + path
                # e.g. GET /tasks/{task_id} → get_tasks_task_id
                tool_name = self._build_tool_name(method, path)

                # Extract path and query parameters separately
                # Path params go in the URL: /tasks/{task_id}
                # Query params go after ?: /tasks?completed=true
                path_params, query_params = self._extract_parameters(
                    operation.get("parameters", [])
                )

                # Extract request body schema if present (POST/PUT)
                request_body_schema = self._extract_request_body(
                    operation.get("requestBody")
                )

                endpoints.append({
                    "tool_name": tool_name,
                    "method": method.upper(),
                    "path": path,
                    "summary": operation.get("summary", f"{method.upper()} {path}"),
                    "description": operation.get("description", ""),
                    "path_params": path_params,
                    "query_params": query_params,
                    "has_request_body": request_body_schema is not None,
                    "request_body_schema": request_body_schema,
                })

        return endpoints

    def _build_tool_name(self, method: str, path: str) -> str:
        """
        Converts HTTP method + path into a valid Python function name.
        GET /tasks/{task_id} → get_tasks_task_id
        POST /users → post_users
        """
        # Remove leading slash, replace / and {} and - with _
        clean_path = path.lstrip("/")
        clean_path = clean_path.replace("/", "_")
        clean_path = clean_path.replace("{", "")
        clean_path = clean_path.replace("}", "")
        clean_path = clean_path.replace("-", "_")

        # Remove double underscores that can appear
        while "__" in clean_path:
            clean_path = clean_path.replace("__", "_")

        tool_name = f"{method}_{clean_path}".rstrip("_")
        return tool_name.lower()

    def _extract_parameters(self, parameters: list) -> tuple[list, list]:
        """
        Splits parameters into path params and query params.

        Path params: defined in URL like /tasks/{task_id}
        Query params: defined after ? like /tasks?completed=true

        Returns (path_params, query_params) as separate lists.
        """
        path_params = []
        query_params = []

        for param in parameters:
            param_info = {
                "name": param.get("name"),
                "required": param.get("required", False),
                "description": param.get("description", ""),
                "type": self._get_param_type(param),
            }
            location = param.get("in")
            if location == "path":
                path_params.append(param_info)
            elif location == "query":
                query_params.append(param_info)

        return path_params, query_params

    def _get_param_type(self, param: dict) -> str:
        """Extract parameter type from OpenAPI schema."""
        schema = param.get("schema", {})
        return schema.get("type", "string")

    def _extract_request_body(self, request_body: Any) -> dict | None:
        """
        Extracts the JSON schema from a request body definition.
        Returns None if no request body exists (GET/DELETE requests).

        Resolves $ref references to actual schema definitions.
        """
        if not request_body:
            return None

        content = request_body.get("content", {})
        json_content = content.get("application/json", {})
        schema = json_content.get("schema", {})

        # Resolve $ref if present
        # FastAPI uses $ref to point to Pydantic model schemas
        # e.g. {"$ref": "#/components/schemas/Task"}
        if "$ref" in schema:
            schema = self._resolve_ref(schema["$ref"])

        return schema if schema else None

    def _resolve_ref(self, ref: str) -> dict:
        """
        Resolves a JSON $ref pointer to the actual schema.
        $ref format: "#/components/schemas/Task"
        Split by / and navigate the spec dict.
        """
        # Remove leading # and split path
        parts = ref.lstrip("#/").split("/")
        result = self.spec
        for part in parts:
            result = result.get(part, {})
        return result