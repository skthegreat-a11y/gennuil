
import os
import time
import logging
import threading
from pathlib import Path
from collections import OrderedDict
from urllib.parse import urlparse

import requests
from ddgs import DDGS
from fastapi import FastAPI, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, FileResponse

# --------------------------------------------------
# CONFIGURATION
# --------------------------------------------------

APP_NAME = "GENNUIL"
VERSION = "3.4.0"

BASE_DIR = Path(__file__).resolve().parent
INDEX_FILE = BASE_DIR / "index.html"

OLLAMA_URL = os.getenv(
    "OLLAMA_URL",
    "http://127.0.0.1:11434"
).rstrip("/")

OLLAMA_MODEL = os.getenv(
    "OLLAMA_MODEL",
    "qwen2.5-coder:7b"
)

SEARCH_TIMEOUT = 8
AI_TIMEOUT = 45
CACHE_TTL = 180
CACHE_LIMIT = 300

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("gennuil")

app = FastAPI(
    title=APP_NAME,
    version=VERSION,
    description="GENNUIL Search Engine API"
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

# --------------------------------------------------
# HTTP SESSION
# --------------------------------------------------

session = requests.Session()

session.headers.update({
    "User-Agent": "GENNUIL/3.4.0"
})

# --------------------------------------------------
# SEARCH CACHE
# --------------------------------------------------

cache = OrderedDict()
cache_lock = threading.Lock()


def cache_get(key):
    now = time.monotonic()

    with cache_lock:
        item = cache.get(key)

        if not item:
            return None

        expires, value = item

        if now > expires:
            del cache[key]
            return None

        cache.move_to_end(key)
        return value


def cache_set(key, value):
    with cache_lock:
        cache[key] = (
            time.monotonic() + CACHE_TTL,
            value
        )

        cache.move_to_end(key)

        while len(cache) > CACHE_LIMIT:
            cache.popitem(last=False)


# --------------------------------------------------
# UTILITIES
# --------------------------------------------------

def valid_url(url):
    if not isinstance(url, str):
        return False

    try:
        parsed = urlparse(url)

        return (
            parsed.scheme in ("http", "https")
            and bool(parsed.netloc)
        )

    except Exception:
        return False


def get_text(value):
    if value is None:
        return ""

    if isinstance(value, dict):
        return str(value.get("description") or "")

    return str(value)


def get_thumbnail(item):
    images = item.get("images") or {}

    if isinstance(images, dict):
        return (
            images.get("large")
            or images.get("medium")
            or images.get("small")
            or item.get("thumbnail")
            or ""
        )

    return item.get("thumbnail") or ""


def normalize_results(items, mode):
    results = []

    for item in items:
        if not isinstance(item, dict):
            continue

        title = item.get("title") or "Untitled"
        url = item.get("href") or item.get("url") or ""

        if not valid_url(url):
            continue

        results.append({
            "title": title,
            "url": url,
            "description": get_text(
                item.get("body")
                or item.get("description")
            ),
            "thumbnail": get_thumbnail(item),
            "source": item.get("source") or "",
            "type": mode
        })

    return results


# --------------------------------------------------
# WEB SEARCH
# --------------------------------------------------

def search_web(query, limit=10):
    with DDGS(timeout=SEARCH_TIMEOUT) as engine:
        raw = list(
            engine.text(
                query,
                max_results=limit,
                safesearch="moderate"
            )
        )

    return normalize_results(raw, "web")


# --------------------------------------------------
# IMAGE SEARCH
# --------------------------------------------------

def search_images(query, limit=10):
    with DDGS(timeout=SEARCH_TIMEOUT) as engine:
        raw = list(
            engine.images(
                query,
                max_results=limit,
                safesearch="moderate"
            )
        )

    results = []

    for item in raw:
        image_url = (
            item.get("image")
            or item.get("thumbnail")
        )

        page_url = (
            item.get("url")
            or image_url
        )

        if not valid_url(image_url):
            continue

        results.append({
            "title": item.get("title") or "Image",
            "url": page_url,
            "image": image_url,
            "thumbnail": item.get("thumbnail") or image_url,
            "description": item.get("title") or "",
            "source": item.get("source") or "",
            "type": "image"
        })

    return results


# --------------------------------------------------
# NEWS SEARCH
# --------------------------------------------------

def search_news(query, limit=10):
    with DDGS(timeout=SEARCH_TIMEOUT) as engine:
        raw = list(
            engine.news(
                query,
                max_results=limit,
                safesearch="moderate"
            )
        )

    results = []

    for item in raw:
        url = item.get("url") or item.get("href")

        if not valid_url(url):
            continue

        results.append({
            "title": item.get("title") or "News",
            "url": url,
            "description": get_text(
                item.get("body")
                or item.get("description")
            ),
            "source": item.get("source") or "",
            "published": item.get("date") or "",
            "thumbnail": item.get("image") or "",
            "type": "news"
        })

    return results


# --------------------------------------------------
# VIDEO SEARCH
# --------------------------------------------------

def search_videos(query, limit=10):
    with DDGS(timeout=SEARCH_TIMEOUT) as engine:
        raw = list(
            engine.videos(
                query,
                max_results=limit,
                safesearch="moderate"
            )
        )

    results = []

    for item in raw:
        video_url = (
            item.get("content")
            or item.get("url")
            or item.get("href")
        )

        if isinstance(video_url, dict):
            video_url = video_url.get("url")

        if not valid_url(video_url):
            continue

        results.append({
            "title": item.get("title") or "Untitled video",
            "url": video_url,
            "description": get_text(
                item.get("description")
                or item.get("body")
            ),
            "thumbnail": get_thumbnail(item),
            "duration": item.get("duration") or "",
            "publisher": item.get("publisher") or "",
            "published": item.get("published") or "",
            "type": "video"
        })

    return results


# --------------------------------------------------
# BROWSER GAME DISCOVERY
# --------------------------------------------------

def search_games(query, limit=10):
    search_query = f"{query} browser games play online"

    with DDGS(timeout=SEARCH_TIMEOUT) as engine:
        raw = list(
            engine.text(
                search_query,
                max_results=limit,
                safesearch="moderate"
            )
        )

    results = []

    for item in raw:
        url = item.get("href") or item.get("url")

        if not valid_url(url):
            continue

        results.append({
            "title": item.get("title") or "Online game",
            "url": url,
            "play_url": url,
            "description": get_text(
                item.get("body")
                or item.get("description")
            ),
            "source": item.get("source") or "",
            "category": "Browser Games",
            "type": "game"
        })

    return results


# --------------------------------------------------
# SEARCH ROUTER
# --------------------------------------------------

def perform_search(query, mode="web", limit=10):
    mode = mode.lower().strip()

    if mode not in (
        "web",
        "images",
        "news",
        "videos",
        "games"
    ):
        raise ValueError("Unsupported search mode")

    cache_key = f"{mode}:{query.lower()}:{limit}"

    cached = cache_get(cache_key)

    if cached is not None:
        return cached, True

    if mode == "web":
        results = search_web(query, limit)

    elif mode == "images":
        results = search_images(query, limit)

    elif mode == "news":
        results = search_news(query, limit)

    elif mode == "videos":
        results = search_videos(query, limit)

    else:
        results = search_games(query, limit)

    cache_set(cache_key, results)

    return results, False


# --------------------------------------------------
# AI ANSWER USING OLLAMA
# --------------------------------------------------

def generate_answer(question, sources):
    context = "\n\n".join([
        (
            f"Title: {item.get('title', '')}\n"
            f"Description: {item.get('description', '')}\n"
            f"URL: {item.get('url', '')}"
        )
        for item in sources[:6]
    ])

    prompt = f"""
You are GENNUIL, an AI search assistant.

Answer the user's question clearly and naturally.

Use the search results as supporting context.
Do not invent facts or pretend you visited a source.
If the results do not contain enough information, say so.

SEARCH RESULTS:
{context}

USER QUESTION:
{question}

ANSWER:
"""

    try:
        response = session.post(
            f"{OLLAMA_URL}/api/generate",
            json={
                "model": OLLAMA_MODEL,
                "prompt": prompt,
                "stream": False
            },
            timeout=AI_TIMEOUT
        )

        response.raise_for_status()

        data = response.json()

        return data.get("response", "").strip()

    except requests.RequestException as error:
        logger.error("Ollama request failed: %s", error)
        return "The AI service is currently unavailable."

    except Exception:
        logger.exception("AI generation failed")
        return "GENNUIL could not generate an answer."


# --------------------------------------------------
# HOMEPAGE
# --------------------------------------------------

@app.get("/", include_in_schema=False)
def home():
    if not INDEX_FILE.is_file():
        logger.error("Homepage file missing: %s", INDEX_FILE)

        return JSONResponse(
            status_code=500,
            content={
                "error": "GENNUIL homepage not found.",
                "expected_file": "index.html",
                "message": "Place index.html beside main.py."
            }
        )

    return FileResponse(
        path=str(INDEX_FILE),
        media_type="text/html"
    )


# --------------------------------------------------
# HEALTH CHECKS
# --------------------------------------------------

@app.get("/health")
@app.get("/api/health")
def health():
    return {
        "name": APP_NAME,
        "status": "online",
        "version": VERSION,
        "homepage": INDEX_FILE.is_file(),
        "search": "available",
        "ai": "configured"
    }


# --------------------------------------------------
# SEARCH API
# --------------------------------------------------

@app.get("/api/search")
def api_search(
    q: str = Query(..., min_length=1),
    mode: str = Query("web"),
    limit: int = Query(10, ge=1, le=30)
):
    query = q.strip()

    if not query:
        return JSONResponse(
            status_code=400,
            content={
                "error": "Search query cannot be empty"
            }
        )

    started = time.perf_counter()

    try:
        results, cached = perform_search(
            query,
            mode,
            limit
        )

        elapsed = round(
            time.perf_counter() - started,
            3
        )

        return {
            "query": query,
            "mode": mode,
            "results": results,
            "total": len(results),
            "cached": cached,
            "search_time": elapsed,
            "version": VERSION
        }

    except ValueError as error:
        return JSONResponse(
            status_code=400,
            content={"error": str(error)}
        )

    except Exception:
        logger.exception("Search failed")

        return JSONResponse(
            status_code=500,
            content={
                "error": "GENNUIL search failed. Please try again."
            }
        )


# --------------------------------------------------
# AI ASK API
# --------------------------------------------------

@app.get("/api/ask")
def api_ask(
    q: str = Query(..., min_length=1)
):
    query = q.strip()

    if not query:
        return JSONResponse(
            status_code=400,
            content={
                "error": "Question cannot be empty"
            }
        )

    try:
        sources, cached = perform_search(
            query,
            "web",
            8
        )

        answer = generate_answer(
            query,
            sources
        )

        return {
            "query": query,
            "answer": answer,
            "sources": sources,
            "total_sources": len(sources),
            "cached_search": cached,
            "version": VERSION
        }

    except Exception:
        logger.exception("Ask endpoint failed")

        return JSONResponse(
            status_code=500,
            content={
                "error": "GENNUIL could not answer this question."
            }
        )


# --------------------------------------------------
# INFORMATION API
# --------------------------------------------------

@app.get("/api/info")
def api_info():
    return {
        "name": APP_NAME,
        "version": VERSION,
        "features": [
            "Fast Web Search",
            "Image Search",
            "News Search",
            "Dedicated Video Search",
            "Browser Games Discovery",
            "AI Answers with Ollama",
            "Search Caching",
            "REST API",
            "Health Monitoring",
            "Retro Internet Directory Homepage"
        ],
        "search_modes": [
            "web",
            "images",
            "news",
            "videos",
            "games"
        ],
        "ai_model": OLLAMA_MODEL
    }


# --------------------------------------------------
# STARTUP
# --------------------------------------------------

@app.on_event("startup")
def startup_event():
    logger.info("%s %s started", APP_NAME, VERSION)
    logger.info("Homepage: %s", INDEX_FILE)
    logger.info("Homepage exists: %s", INDEX_FILE.is_file())
    logger.info("Ollama URL: %s", OLLAMA_URL)
    logger.info("AI model: %s", OLLAMA_MODEL)


@app.on_event("shutdown")
def shutdown_event():
    session.close()
    logger.info("%s stopped", APP_NAME)
