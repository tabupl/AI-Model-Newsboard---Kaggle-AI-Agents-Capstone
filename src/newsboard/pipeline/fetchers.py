"""Deterministic API fetchers for the ingestion pipeline.

"Shift intelligence left" (architecture.md §5): everything here is plain
Python — fixed queries, field projection, sanitization, diffing. No LLM
decides what to fetch; LLM steps downstream only judge what the fetched data
means. All third-party prose passes through pipeline.sanitize before it can
reach a model. Endpoint facts per specs/research-notes.md.
"""

from __future__ import annotations

import os
import time
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone

import httpx

from newsboard.pipeline.sanitize import sanitize_html, sanitize_text

HF_API = "https://huggingface.co/api/models"
HF_RESOLVE = "https://huggingface.co/{repo_id}/raw/main/README.md"
ARXIV_API = "https://export.arxiv.org/api/query"
HN_SEARCH = "https://hn.algolia.com/api/v1/search_by_date"
HN_ITEM = "https://hn.algolia.com/api/v1/items/{id}"


def _hf_headers() -> dict:
    if token := os.environ.get("HF_TOKEN"):
        return {"Authorization": f"Bearer {token}"}
    return {}


# -- Hugging Face -----------------------------------------------------------


def fetch_hf_new_models(since_days: int, limit: int = 100) -> list[dict]:
    """Newest text-generation repos plus a trending pass — the raw material
    the triage agent picks genuine model releases from."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=since_days)).isoformat()
    seen: dict[str, dict] = {}
    for params in (
        {"sort": "createdAt", "direction": -1, "limit": limit,
         "pipeline_tag": "text-generation"},
        {"sort": "trendingScore", "direction": -1, "limit": 30},
    ):
        resp = httpx.get(HF_API, params=params, headers=_hf_headers(), timeout=60)
        resp.raise_for_status()
        for m in resp.json():
            created = m.get("createdAt") or ""
            if params["sort"] == "createdAt" and created < cutoff:
                continue
            seen.setdefault(
                m["id"],
                {
                    "repo_id": m["id"],
                    "created_at": created[:10],
                    "pipeline_tag": m.get("pipeline_tag"),
                    "library": m.get("library_name"),
                    "downloads": m.get("downloads"),
                    "likes": m.get("likes"),
                    "trending_score": m.get("trendingScore"),
                    # Tags carry the load-bearing joins (license:*, arxiv:*,
                    # base_model:*) — keep those, cap the rest.
                    "tags": sorted(
                        t for t in (m.get("tags") or [])
                        if t.split(":")[0] in ("license", "arxiv", "base_model")
                    )[:12]
                    + [t for t in (m.get("tags") or []) if ":" not in t][:8],
                },
            )
    return list(seen.values())


def fetch_hf_details(repo_ids: list[str]) -> list[dict]:
    """Detail + model card for triage-picked repos only (keeps request count
    proportional to picks, not to everything new on the Hub)."""
    details = []
    for repo_id in repo_ids[:10]:
        try:
            resp = httpx.get(
                f"{HF_API}/{repo_id}", headers=_hf_headers(), timeout=60
            )
            resp.raise_for_status()
        except httpx.HTTPError:
            continue
        raw = resp.json()
        card_data = raw.get("cardData") or {}
        safetensors = raw.get("safetensors") or {}
        detail = {
            "repo_id": repo_id,
            "created_at": (raw.get("createdAt") or "")[:10],
            "license": card_data.get("license"),
            "params_total": safetensors.get("total"),
            "gated": raw.get("gated"),
            "tags": [t for t in (raw.get("tags") or []) if t.startswith("arxiv:")],
            "model_index_scores": _model_index_scores(card_data),
            "card_excerpt": _fetch_card(repo_id),
        }
        details.append(detail)
    return details


def _model_index_scores(card_data: dict) -> list[dict]:
    """Flatten cardData['model-index'] benchmark results (HF's structured
    eval metadata) into {benchmark, value} pairs for the extractor."""
    scores = []
    for entry in card_data.get("model-index") or []:
        for result in entry.get("results") or []:
            dataset = (result.get("dataset") or {}).get("name") or ""
            for metric in result.get("metrics") or []:
                if metric.get("value") is not None:
                    scores.append(
                        {
                            "benchmark": sanitize_text(dataset, 80),
                            "metric": sanitize_text(str(metric.get("type")), 40),
                            "value": metric["value"],
                            "verified": metric.get("verified", False),
                        }
                    )
    return scores[:20]


def _fetch_card(repo_id: str) -> str:
    try:
        resp = httpx.get(
            HF_RESOLVE.format(repo_id=repo_id),
            headers=_hf_headers(),
            timeout=60,
            follow_redirects=True,
        )
        resp.raise_for_status()
    except httpx.HTTPError:
        return ""
    return sanitize_text(resp.text, max_chars=4000)


# -- arXiv -------------------------------------------------------------------

_ATOM = "{http://www.w3.org/2005/Atom}"


def fetch_arxiv_recent(since_days: int, max_results: int = 60) -> list[dict]:
    query = (
        "(cat:cs.CL OR cat:cs.LG OR cat:cs.AI) AND "
        '(ti:"language model" OR abs:LLM OR ti:multimodal)'
    )
    resp = httpx.get(
        ARXIV_API,
        params={
            "search_query": query,
            "sortBy": "submittedDate",
            "sortOrder": "descending",
            "start": 0,
            "max_results": max_results,
        },
        timeout=60,
    )
    resp.raise_for_status()
    cutoff = (datetime.now(timezone.utc) - timedelta(days=since_days)).strftime(
        "%Y-%m-%d"
    )
    papers = []
    for entry in ET.fromstring(resp.text).findall(f"{_ATOM}entry"):
        published = (entry.findtext(f"{_ATOM}published") or "")[:10]
        if published < cutoff:
            continue
        arxiv_id = (entry.findtext(f"{_ATOM}id") or "").rsplit("/", 1)[-1]
        papers.append(
            {
                "arxiv_id": arxiv_id.split("v")[0],
                "published": published,
                "title": sanitize_text(entry.findtext(f"{_ATOM}title"), 200),
                "abstract": sanitize_text(entry.findtext(f"{_ATOM}summary"), 1000),
                "authors": [
                    sanitize_text(a.findtext(f"{_ATOM}name"), 60)
                    for a in entry.findall(f"{_ATOM}author")[:5]
                ],
            }
        )
    return papers


# -- Hacker News (Algolia) ----------------------------------------------------


def search_hn_stories(query: str, since_days: int = 90, min_points: int = 50) -> list[dict]:
    cutoff = int(time.time()) - since_days * 86400
    resp = httpx.get(
        HN_SEARCH,
        params={
            "query": f'"{query}"',
            "tags": "story",
            "numericFilters": f"points>{min_points},created_at_i>{cutoff}",
            "hitsPerPage": 10,
        },
        timeout=30,
    )
    resp.raise_for_status()
    return [
        {
            "object_id": hit["objectID"],
            "title": sanitize_text(hit.get("title"), 200),
            "url": hit.get("url")
            or f"https://news.ycombinator.com/item?id={hit['objectID']}",
            "points": hit.get("points"),
            "num_comments": hit.get("num_comments"),
            "created_at": (hit.get("created_at") or "")[:10],
        }
        for hit in resp.json().get("hits", [])
    ]


def fetch_hn_comments(object_id: str, max_comments: int = 12) -> dict:
    resp = httpx.get(HN_ITEM.format(id=object_id), timeout=30)
    resp.raise_for_status()
    item = resp.json()
    comments = [
        sanitize_html(child.get("text"), 800)
        for child in (item.get("children") or [])[:max_comments]
        if child.get("text")
    ]
    return {
        "title": sanitize_text(item.get("title"), 200),
        "points": item.get("points"),
        "comments": comments,
    }
