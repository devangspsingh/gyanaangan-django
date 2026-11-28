import os
from starlette.responses import JSONResponse, HTMLResponse, Response
from asgiref.sync import sync_to_async

from mcp.server.mcpserver import MCPServer
from mcp.server.transport_security import TransportSecuritySettings

from .tools import register_tools
from . import blog_operations, resource_operations

MCP_AUTH_TOKEN = os.getenv("MCP_AUTH_TOKEN", "")

# Initialize MCPServer instance
mcp_server = MCPServer(
    name="gyanaangan-mcp",
    version="0.4.0",
    instructions=(
        "Manage GyanAangan BLOG POSTS and ACADEMIC RESOURCES (study materials) with strict domain separation.\n\n"
        "1. STRICT DOMAIN SEPARATION (NEVER CONFUSE BLOGS WITH ACADEMIC RESOURCES):\n"
        "- BLOG POSTS (`list_blog_posts`, `get_blog_post`, `create_blog_post`, `update_blog_post`, `append_to_blog_post`, "
        "`publish_blog_post`, `revert_to_draft`, `delete_blog_post`, `list_categories`, `create_category`, `get_blog_stats`): "
        "Editorial articles, guides, announcements, and news published at /blog/<slug>.\n"
        "- ACADEMIC RESOURCES (`list_academic_catalog`, `list_subjects`, `list_resources`, `get_resource`, `extract_resource_pdf_text`, `create_resource`, "
        "`update_resource`, `append_to_resource_content`, `publish_resource`, `unpublish_resource`, `delete_resource`): "
        "Course study materials (Notes, PYQs, Lab Manuals, Videos, Images, PDFs, Rich-Text HTML study guides) linked to a "
        "specific Subject under a Course -> Stream -> Year (e.g. B.Tech -> Computer Science -> 4th Year -> Machine Learning), "
        "published at /resources/<slug> and /<course>/<stream>/<year>/<subject>/<slug>.\n"
        "NEVER use blog tools when the user asks to create/edit/find subject notes, PYQs, syllabus, lab manuals, or course resources, "
        "and NEVER use resource tools when the user asks to write/edit a blog post.\n\n"
        "2. ACADEMIC RESOURCE WORKFLOW (ALWAYS SELECT EXACT OPTIONS):\n"
        "- Before calling `create_resource`, ALWAYS call `list_academic_catalog` and/or `list_subjects` (filtered by course, stream, year) "
        "to confirm the exact Subject ID/slug, valid `resource_type` ('notes', 'pyq', 'lab manual', 'video', 'image', 'pdf'), "
        "`educational_year`, and `privacy` (['view'] or ['view', 'download']).\n\n"
        "3. DIRECT PUBLISHING ALLOWED:\n"
        "- You are fully authorized to publish both blog posts and academic resources directly to the live site. "
        "When the user asks to publish or create a live post/resource, set status='published' directly in `create_blog_post` / `create_resource` "
        "or call `publish_blog_post` / `publish_resource`. You do NOT need to save as draft first unless requested.\n\n"
        "4. CRITICAL RICH-TEXT HTML FORMATTING REQUIREMENT:\n"
        "- For BOTH blog post `content` AND academic resource `content`, ALWAYS provide clean, valid semantic HTML "
        "(e.g. <h2>, <h3>, <h4>, <p>, <ul>, <ol>, <li>, <blockquote>, <code>, <pre>, <strong>, <em>, <a>, <table>). "
        "NEVER output raw unformatted Markdown (#, **, -) in HTML content fields.\n"
        "- Blog featured cover images can be added or updated via HTTP/HTTPS URLs or base64 data URIs."
    )
)

# Register all tools
register_tools(mcp_server)

# Create underlying Streamable HTTP app (handles MCP JSON-RPC protocol)
_streamable_app = mcp_server.streamable_http_app(
    streamable_http_path="/mcp",
    transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False)
)

async def mcp_asgi_app(scope, receive, send):
    """Unified ASGI entrypoint for Django routing /mcp and /sse."""
    if scope["type"] == "lifespan":
        await _streamable_app(scope, receive, send)
        return

    if scope["type"] != "http":
        await _streamable_app(scope, receive, send)
        return

    path = scope.get("path", "")
    method = scope.get("method", "GET")

    async def send_with_cors(response: Response):
        response.headers["Access-Control-Allow-Origin"] = "*"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, HEAD, OPTIONS, DELETE"
        response.headers["Access-Control-Allow-Headers"] = "*"
        await response(scope, receive, send)

    # 1. CORS Preflight
    if method == "OPTIONS":
        res = Response(status_code=204)
        await send_with_cors(res)
        return

    # 2. HEAD Probe (Essential for Google Gemini MCP validation)
    if method == "HEAD":
        res = Response(
            status_code=200,
            headers={
                "Content-Type": "text/event-stream",
                "Cache-Control": "no-cache",
                "Connection": "keep-alive"
            }
        )
        await send_with_cors(res)
        return

    # 3. Health check endpoint (/mcp/health)
    if path in ["/mcp/health", "/health"]:
        try:
            blog_stats = await sync_to_async(blog_operations.get_blog_stats)()
            res_stats = await sync_to_async(resource_operations.get_resource_stats)()
            res = JSONResponse({
                "status": "healthy",
                "mcp_server": "gyanaangan-mcp",
                "version": "0.4.0",
                "django_embedded": True,
                "stats": blog_stats,
                "resource_stats": res_stats,
                "auth_required": bool(MCP_AUTH_TOKEN)
            })
        except Exception as e:
            res = JSONResponse({"status": "unhealthy", "error": str(e)}, status_code=500)
        await send_with_cors(res)
        return

    # 4. Token & OAuth2 Authentication
    headers = dict(scope.get("headers", []))
    auth_header = headers.get(b"authorization", b"").decode("latin-1")
    token = ""
    if auth_header.startswith("Bearer "):
        token = auth_header[7:].strip()
    elif "token=" in scope.get("query_string", b"").decode("latin-1"):
        import urllib.parse
        qs = urllib.parse.parse_qs(scope.get("query_string", b"").decode("latin-1"))
        token = qs.get("token", [""])[0]

    is_authenticated = False
    if MCP_AUTH_TOKEN and token == MCP_AUTH_TOKEN:
        is_authenticated = True
    elif token:
        try:
            from oauth2_provider.models import AccessToken
            from django.utils import timezone
            def check_oauth(tok):
                return AccessToken.objects.filter(token=tok, expires__gt=timezone.now()).exists()
            is_authenticated = await sync_to_async(check_oauth)(token)
        except Exception:
            pass

    if (MCP_AUTH_TOKEN or token) and not is_authenticated:
        headers_dict = dict(scope.get("headers", []))
        host = headers_dict.get(b"host", b"api.gyanaangan.in").decode("latin-1")
        proto = headers_dict.get(b"x-forwarded-proto", b"https").decode("latin-1")
        metadata_url = f"{proto}://{host}/.well-known/oauth-protected-resource"
        res = JSONResponse(
            {"error": "Unauthorized. Please provide a valid Bearer or OAuth token."},
            status_code=401,
            headers={"WWW-Authenticate": f'Bearer realm="gyanaangan", error="invalid_token", resource_metadata="{metadata_url}"'}
        )
        await send_with_cors(res)
        return

    # 5. Route to MCP Streamable App
    # Ensure the inner app receives path '/mcp'
    new_scope = dict(scope)
    new_scope["path"] = "/mcp"
    new_scope["raw_path"] = b"/mcp"
    await _streamable_app(new_scope, receive, send)
