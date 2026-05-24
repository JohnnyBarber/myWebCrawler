# -*- coding: utf-8 -*-
import asyncio
import json
import os
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

router = APIRouter(prefix="/analyze", tags=["analyze"])

PROMPT_TEMPLATE = """\
You analyze Chinese social media posts (Xiaohongshu/小红书) about stocks and finance.

Post title: {title}
Post content: {desc}

Return a JSON object with exactly two keys:
- "summary": 1-2 sentence English summary of the post's main financial message.
- "stocks": array of stocks/securities mentioned, each with:
    "name": stock name (preserve original Chinese or English name)
    "code": ticker/symbol if explicitly stated (e.g. "600519", "AAPL"), else null
    "intent": one of "buy" (bullish/recommends buying), "sell" (bearish/recommends selling), \
"hold" (hold or wait), "mention" (referenced without clear directional view)

Rules:
- If no stocks are explicitly discussed, return an empty array for stocks.
- Return only valid JSON. No markdown fences. No extra text.\
"""

_RATE_LIMIT_KEYWORDS = ("quota", "resource_exhausted", "429", "rate limit", "rateerror", "too many requests")


class RateLimitError(Exception):
    pass


class PostInput(BaseModel):
    note_id: str
    title: Optional[str] = ""
    desc: Optional[str] = ""


class StockSignal(BaseModel):
    name: str
    code: Optional[str] = None
    intent: str  # buy | sell | hold | mention


class PostAnalysis(BaseModel):
    note_id: str
    summary: str
    stocks: list[StockSignal]
    error: Optional[str] = None


class AnalyzeRequest(BaseModel):
    posts: list[PostInput]


async def _analyze_one(model, post: PostInput) -> PostAnalysis:
    prompt = PROMPT_TEMPLATE.format(title=post.title or "", desc=post.desc or "")
    try:
        response = await model.generate_content_async(prompt)
        text = response.text.strip()
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        data = json.loads(text.strip())
        stocks = [
            StockSignal(
                name=s.get("name", ""),
                code=s.get("code") or None,
                intent=s.get("intent", "mention"),
            )
            for s in data.get("stocks", [])
            if s.get("name")
        ]
        return PostAnalysis(
            note_id=post.note_id,
            summary=data.get("summary", ""),
            stocks=stocks,
        )
    except Exception as exc:
        err_str = str(exc)
        if any(kw in err_str.lower() for kw in _RATE_LIMIT_KEYWORDS):
            raise RateLimitError(err_str)
        return PostAnalysis(note_id=post.note_id, summary="", stocks=[], error=err_str[:200])


def _find_project_root() -> str:
    """Walk up from this file to find the project root (contains pyproject.toml)."""
    here = os.path.abspath(os.path.dirname(__file__))
    for _ in range(5):
        if os.path.exists(os.path.join(here, "pyproject.toml")):
            return here
        here = os.path.dirname(here)
    return os.getcwd()


@router.post("/posts")
async def analyze_posts(request: AnalyzeRequest):
    """Analyze posts via Google Gemini. Returns partial results if rate limit is hit."""
    api_key = os.environ.get("GOOGLE_API_KEY")
    if not api_key:
        # Fallback: try loading .env directly from the project root
        try:
            from dotenv import load_dotenv
            load_dotenv(dotenv_path=os.path.join(_find_project_root(), ".env"), override=True)
            api_key = os.environ.get("GOOGLE_API_KEY")
        except Exception:
            pass
    if not api_key:
        raise HTTPException(
            status_code=503,
            detail=(
                "GOOGLE_API_KEY is not set. "
                "Get a free key at https://aistudio.google.com/ and add it to your .env file."
            ),
        )

    try:
        import google.generativeai as genai
    except ImportError:
        raise HTTPException(status_code=503, detail="google-generativeai package not installed. Run: uv sync")

    genai.configure(api_key=api_key)
    model = genai.GenerativeModel(
        model_name="gemini-2.0-flash",
        generation_config=genai.types.GenerationConfig(temperature=0.2, max_output_tokens=512),
    )

    results: list[PostAnalysis] = []
    rate_limited = False
    batch_size = 5

    for i in range(0, len(request.posts), batch_size):
        batch = request.posts[i : i + batch_size]
        batch_results = await asyncio.gather(
            *[_analyze_one(model, p) for p in batch],
            return_exceptions=True,
        )
        for r in batch_results:
            if isinstance(r, RateLimitError):
                rate_limited = True
            elif isinstance(r, Exception):
                pass  # unexpected — skip silently
            else:
                results.append(r)

        if rate_limited:
            break

        if i + batch_size < len(request.posts):
            await asyncio.sleep(1.0)  # stay under 15 RPM free limit

    return {
        "results": [r.model_dump() for r in results],
        "rate_limited": rate_limited,
    }
