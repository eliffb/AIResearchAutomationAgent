"""
FastAPI application for the AI Research Automation Agent.

This module provides REST API endpoints for interacting with
the multi-agent research system.
"""

import os
from pathlib import Path
from typing import Literal
import logging
import re

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, Field
from starlette.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from src.api.limits import RequestGuard
from src.api.samples import router as samples_router
from src.core.html_utils import REPORT_CSP, render_report_html
from src.core.config import get_settings
from src.core.orchestrator import Orchestrator

logger = logging.getLogger(__name__)


app = FastAPI(
    title="AI Research Automation Agent",
    description="Multi-agent system for automated research and analysis",
    version="1.0.0"
)
app.add_middleware(
    CORSMiddleware,
    # The UI is served from the same origin, so cross-origin access is opt-in
    # via CORS_ORIGINS (comma-separated). Credentials are not needed.
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "").split(",") if o.strip()],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# =========================================
# CONFIGURATION
# =========================================
REPORTS_DIR = Path("reports")
STATIC_DIR = Path("static")

# Ensure the reports directory exists BEFORE StaticFiles is mounted.
# StaticFiles raises RuntimeError at import time when its directory is missing,
# which would stop the app from booting on a clean deployment: reports/ is
# git-ignored and therefore absent from a fresh checkout.
REPORTS_DIR.mkdir(parents=True, exist_ok=True)

# =========================================
# INITIALIZATION
# =========================================
_orchestrator: Orchestrator | None = None


def get_orchestrator() -> Orchestrator:
    """Create the orchestrator lazily so importing the app never needs API keys."""
    global _orchestrator
    if _orchestrator is None:
        _orchestrator = Orchestrator()
    return _orchestrator


guard = RequestGuard()


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return response


def _cache_key(kwargs: dict) -> str:
    norm = {k: (v.strip().lower() if isinstance(v, str) else v) for k, v in sorted(kwargs.items())}
    return repr(norm)


def run_guarded(request: Request, **kwargs) -> dict:
    """Run the agent behind API key, cache, rate limit, daily budget and concurrency limits."""
    guard.check_api_key(request)
    key = _cache_key(kwargs)
    cached = guard.cache.get(key)
    if cached is not None:  # free: no LLM/search call, does not count against limits
        return {**cached, "cached": True}

    with guard.admit(guard.client_id(request)):
        result = get_orchestrator().run(**kwargs)

    if "error" not in result:
        guard.budget.record_tokens(result.get("metrics", {}).get("total_tokens", 0))
        s = get_settings()
        guard.cache.set(key, result, s.result_cache_ttl_s, s.result_cache_size)
    return result


def _internal_error(what: str, exc: Exception) -> HTTPException:
    """Log details server-side; never leak exception text (may contain provider/internal info)."""
    logger.exception("%s failed", what)
    return HTTPException(status_code=500, detail=f"{what} failed due to an internal error")


# Reports are served only through /reports/view and /reports/pdf (validated names,
# sanitized HTML, CSP); the raw reports directory is intentionally NOT mounted.

# =========================================
# HELPER FUNCTIONS
# =========================================

def convert_markdown_to_html(markdown_content: str, title: str = "Report") -> str:
    """Render Markdown as a complete, sanitized HTML document (see src.core.html_utils)."""
    return render_report_html(markdown_content, title)


# =========================================
# REQUEST MODELS
# =========================================

Depth = Literal["short", "detailed"]


class OverviewRequest(BaseModel):
    """Request model for overview research."""
    topic: str = Field(max_length=200)
    depth: Depth = "short"


class CompareRequest(BaseModel):
    """Request model for comparative research."""
    item_a: str = Field(max_length=200)
    item_b: str = Field(max_length=200)
    depth: Depth = "short"


class CustomRequest(BaseModel):
    """Request model for custom research with automatic mode detection."""
    query: str = Field(max_length=400)
    depth: Depth = "short"


# =========================================
# ENDPOINTS
# =========================================

@app.get("/health")
async def health_check():
    """
    Health check endpoint.

    Returns a simple status message to verify the API is running.

    Returns:
        dict: {"status": "ok"}
    """
    return {"status": "ok"}


@app.post("/research/overview")
def research_overview(req: OverviewRequest, request: Request):
    """
    Perform overview research on a single topic.

    Args:
        req: OverviewRequest containing topic and depth

    Returns:
        dict: Research results with status, report_path, etc.

    Raises:
        HTTPException: 400 if validation fails, 500 if pipeline fails
    """
    try:
        # Validate topic
        if not req.topic or not req.topic.strip():
            raise HTTPException(
                status_code=400,
                detail="Topic cannot be empty"
            )

        # Call orchestrator
        result = run_guarded(request,
            mode="overview",
            topic=req.topic,
            depth=req.depth
        )

        # Check for errors in result
        if "error" in result:
            raise HTTPException(
                status_code=400,
                detail=f"Research failed at {result.get('stage', 'unknown')} stage: {result['error']}"
            )

        return result

    except HTTPException:
        raise
    except Exception as e:
        raise _internal_error("Overview research", e)


@app.post("/research/compare")
def research_compare(req: CompareRequest, request: Request):
    """
    Perform comparative research between two items.

    Args:
        req: CompareRequest containing item_a, item_b, and depth

    Returns:
        dict: Comparison results with status, report_path, etc.

    Raises:
        HTTPException: 400 if validation fails, 500 if pipeline fails
    """
    try:
        # Validate items
        if not req.item_a or not req.item_a.strip():
            raise HTTPException(
                status_code=400,
                detail="item_a cannot be empty"
            )

        if not req.item_b or not req.item_b.strip():
            raise HTTPException(
                status_code=400,
                detail="item_b cannot be empty"
            )

        # Call orchestrator
        result = run_guarded(request,
            mode="compare",
            item_a=req.item_a,
            item_b=req.item_b,
            depth=req.depth
        )

        # Check for errors in result
        if "error" in result:
            raise HTTPException(
                status_code=400,
                detail=f"Comparison failed at {result.get('stage', 'unknown')} stage: {result['error']}"
            )

        return result

    except HTTPException:
        raise
    except Exception as e:
        raise _internal_error("Comparison research", e)


@app.post("/research/custom")
def research_custom(req: CustomRequest, request: Request):
    """
    Perform custom research with automatic mode detection.

    Detects whether to use overview or compare mode based on query content.
    If query contains " vs ", uses compare mode. Otherwise uses overview mode.

    Args:
        req: CustomRequest containing query and depth

    Returns:
        dict: Research results (same structure as overview/compare)

    Raises:
        HTTPException: 400 if validation fails, 500 if pipeline fails
    """
    try:
        # Validate query
        if not req.query or not req.query.strip():
            raise HTTPException(
                status_code=400,
                detail="Query cannot be empty"
            )

        query = req.query.strip()
        depth = req.depth

        # Detect mode based on query content
        if re.search(r"\s+vs\.?\s+", query, flags=re.I):
            # COMPARE MODE
            # Split on "vs" (case insensitive); item names keep their original casing
            parts = re.split(r"\s+vs\.?\s+", query, flags=re.I)

            if len(parts) != 2:
                raise HTTPException(
                    status_code=400,
                    detail="Invalid comparison query. Use format: 'item1 vs item2'"
                )

            item_a = parts[0].strip()
            item_b = parts[1].strip()

            # Validate items
            if not item_a or not item_b:
                raise HTTPException(
                    status_code=400,
                    detail="Both items must be non-empty for comparison"
                )

            # Call orchestrator in compare mode
            result = run_guarded(request,
                mode="compare",
                item_a=item_a,
                item_b=item_b,
                depth=depth
            )

        else:
            # OVERVIEW MODE
            topic = query

            # Call orchestrator in overview mode
            result = run_guarded(request,
                mode="overview",
                topic=topic,
                depth=depth
            )

        # Check for errors in result
        if "error" in result:
            raise HTTPException(
                status_code=400,
                detail=f"Custom research failed at {result.get('stage', 'unknown')} stage: {result['error']}"
            )

        return result

    except HTTPException:
        raise
    except Exception as e:
        raise _internal_error("Custom research", e)


@app.get("/reports/pdf/{filename}")
async def download_pdf(filename: str):
    """
    Download a PDF report file.

    Serves the PDF file with proper Content-Type and Content-Disposition headers
    for download. Validates that the file exists in the reports directory and
    prevents directory traversal attacks.

    Args:
        filename: Name of the PDF file (e.g., "20251204_123456_overview.pdf")

    Returns:
        FileResponse: PDF file with appropriate headers

    Raises:
        HTTPException: 404 if file not found

    Example:
        curl http://localhost:8000/reports/pdf/20251204_123456_overview.pdf
    """
    # Sanitize filename to prevent directory traversal
    safe_filename = os.path.basename(filename)

    # Construct full file path
    file_path = REPORTS_DIR / safe_filename

    # Check if file exists
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Report not found"
        )

    # Validate it's a PDF file
    if not safe_filename.endswith('.pdf'):
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Only PDF files are supported."
        )

    # Return file with proper headers
    return FileResponse(
        path=str(file_path),
        media_type="application/pdf",
        headers={"Content-Disposition": f"attachment; filename={safe_filename}"}
    )


@app.get("/reports/view/{filename}")
async def view_report(filename: str, format: str = Query("json", pattern="^(html|json)$")):
    """
    View a Markdown report as HTML or JSON.

    Reads the markdown file from the reports directory, converts it to HTML
    with proper styling and extensions (code blocks, tables, TOC), and returns
    it in the requested format.

    Args:
        filename: Name of the markdown file (e.g., "20251204_123456_overview.md")
        format: Response format - "html" or "json" (default: "json")
               - "json": Returns {"html": str, "title": str}
               - "html": Returns raw HTML content with text/html media type

    Returns:
        Response | dict: HTML Response or JSON dict based on format parameter

    Raises:
        HTTPException: 404 if file not found, 400 if not a markdown file

    Examples:
        # Get JSON response (default)
        curl http://localhost:8000/reports/view/20251204_123456_overview.md

        # Get HTML response
        curl http://localhost:8000/reports/view/20251204_123456_overview.md?format=html
    """
    # Sanitize filename to prevent directory traversal
    safe_filename = os.path.basename(filename)

    # Construct full file path
    file_path = REPORTS_DIR / safe_filename

    # Check if file exists
    if not file_path.exists() or not file_path.is_file():
        raise HTTPException(
            status_code=404,
            detail="Report not found"
        )

    # Validate it's a markdown file
    if not safe_filename.endswith('.md'):
        raise HTTPException(
            status_code=400,
            detail="Invalid file type. Only Markdown files are supported."
        )

    try:
        # Read markdown content
        with open(file_path, 'r', encoding='utf-8') as f:
            markdown_content = f.read()

        # Convert markdown to HTML using helper function
        wrapped_html = convert_markdown_to_html(markdown_content, title=safe_filename)

        # Return based on requested format
        if format == "html":
            return Response(
                content=wrapped_html,
                media_type="text/html",
                headers={"Content-Security-Policy": REPORT_CSP},
            )
        else:
            # Default: JSON format
            return {
                "html": wrapped_html,
                "title": safe_filename
            }

    except Exception as e:
        raise _internal_error("Report rendering", e)


app.include_router(samples_router)


# =========================================
# FRONTEND (must stay LAST in this file)
# =========================================
# Mounting StaticFiles at "/" acts as a catch-all: any path not matched by the
# API routes above falls through to it. Because Starlette matches routes in
# registration order, this mount MUST be declared after every API route --
# moving it higher up would shadow /health, /research/* and /reports/*.
#
# html=True makes the mount serve static/index.html for "/" and fall back to it
# for unknown paths, so the UI loads at the root URL instead of the previous
# {"detail":"Not Found"} response.
if STATIC_DIR.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=STATIC_DIR, html=True),
        name="frontend"
    )
