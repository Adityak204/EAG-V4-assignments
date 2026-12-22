"""Custom tools for the CineAgent.

Every tool:
  - has a clear name and a described JSON schema (TOOL_SCHEMAS, injected into
    the system prompt),
  - returns a JSON *string*: either {"results": ...} or {"error": "..."} with
    a helpful message telling the LLM how to fix the call,
  - fetches live data through the shared web_search() helper (DuckDuckGo via
    the ddgs metasearch library).

Tools:
  1. get_release_date(movie_title)
  2. find_upcoming_movies(genre, as_of_date="")
  3. check_availability(movie_title, location)
  4. check_availability_within_budget(movie_title, location, budget)
"""

import json
import re
import time
from datetime import datetime

from ddgs import DDGS

CACHE_TTL_SECONDS = 300
KNOWN_GENRES = [
    "action", "adventure", "animation", "comedy", "crime", "drama",
    "fantasy", "horror", "mystery", "romance", "sci-fi", "thriller",
]

_cache: dict[str, tuple[float, dict]] = {}


def web_search(query: str, max_results: int = 4) -> dict:
    """Run a web search and return {"results": [...]} or {"error": ...}.

    Retries a couple of times because search backends occasionally rate-limit
    or return a transient "No results found".
    """
    cached = _cache.get(query)
    if cached and time.time() - cached[0] < CACHE_TTL_SECONDS:
        return cached[1]
    last_error = ""
    for attempt in range(3):
        try:
            hits = DDGS().text(query, max_results=max_results, backend="auto")
            if hits:
                payload = {
                    "results": [
                        {
                            "title": h.get("title", ""),
                            "url": h.get("href", ""),
                            "snippet": h.get("body", ""),
                        }
                        for h in hits
                    ]
                }
                _cache[query] = (time.time(), payload)
                return payload
            last_error = "the search backend returned no results"
        except Exception as e:
            last_error = f"{type(e).__name__}: {e}"
        if attempt < 2:
            time.sleep(1.5 * (attempt + 1))
    return {
        "error": (
            f"Web search failed for '{query}' ({last_error}). "
            "Try again, or rephrase with a simpler query."
        )
    }


def _dumps(obj: dict) -> str:
    return json.dumps(obj, ensure_ascii=False)


_DATE_PATTERNS = [
    r"\b(\d{1,2}(?:st|nd|rd|th)?\s+[A-Z][a-z]+\s+\d{4})\b",
    r"\b([A-Z][a-z]+\s+\d{1,2}(?:st|nd|rd|th)?,?\s+\d{4})\b",
    r"\b(\d{4}-\d{2}-\d{2})\b",
    r"\b([A-Z][a-z]+\s+\d{4})\b",
]


def _extract_dates(results: list[dict]) -> list[str]:
    found: list[str] = []
    for item in results:
        text = f"{item.get('title', '')} {item.get('snippet', '')}"
        for pattern in _DATE_PATTERNS:
            for match in re.findall(pattern, text):
                if match not in found:
                    found.append(match)
    return found[:5]


def get_release_date(movie_title: str) -> str:
    """Release date of a movie (theatrical and/or streaming)."""
    movie_title = (movie_title or "").strip()
    if not movie_title:
        return _dumps({
            "error": (
                "Missing required argument 'movie_title'. "
                "Example: get_release_date({\"movie_title\": \"Avengers: Doomsday\"})"
            )
        })
    data = web_search(f'"{movie_title}" release date')
    if "error" in data:
        return _dumps({
            "error": (
                f"Could not find a release date for '{movie_title}'. "
                f"Details: {data['error']} "
                "Check the movie title spelling or use the full official title."
            )
        })
    results = data["results"]
    return _dumps({
        "movie": movie_title,
        "date_candidates": _extract_dates(results),
        "results": results,
    })


def find_upcoming_movies(genre: str, as_of_date: str = "") -> str:
    """Upcoming movies of a genre, as of a given date (defaults to today)."""
    genre = (genre or "").strip()
    if not genre:
        return _dumps({
            "error": (
                "Missing required argument 'genre'. "
                f"Known genres: {', '.join(KNOWN_GENRES)}."
            )
        })
    as_of = (as_of_date or "").strip() or datetime.now().strftime("%B %Y")
    data = web_search(f"upcoming {genre} movies {as_of}", max_results=5)
    if "error" in data:
        hint = (
            "" if genre.lower() in KNOWN_GENRES
            else f" Known genres: {', '.join(KNOWN_GENRES)}."
        )
        return _dumps({
            "error": (
                f"Could not find upcoming '{genre}' movies for '{as_of}'. "
                f"Details: {data['error']}{hint}"
            )
        })
    return _dumps({
        "genre": genre,
        "as_of": as_of,
        "results": data["results"],
    })


def check_availability(movie_title: str, location: str) -> str:
    """Where a movie can be watched (OTT / cinemas) in a given location."""
    movie_title = (movie_title or "").strip()
    location = (location or "").strip()
    if not movie_title or not location:
        return _dumps({
            "error": (
                "Both 'movie_title' and 'location' are required. "
                "Example: check_availability({\"movie_title\": \"The Odyssey\", "
                "\"location\": \"India\"})"
            )
        })
    data = web_search(f'"{movie_title}" where to watch {location}')
    if "error" in data:
        return _dumps({
            "error": (
                f"Could not find where to watch '{movie_title}' in '{location}'. "
                f"Details: {data['error']} "
                "Check spelling, or try a nearby city/country name."
            )
        })
    return _dumps({
        "movie": movie_title,
        "location": location,
        "results": data["results"],
    })


def check_availability_within_budget(
    movie_title: str, location: str, budget: str
) -> str:
    """Availability of a movie within a budget, in a given location.

    Runs two searches: where to watch, and local ticket / streaming prices.
    """
    movie_title = (movie_title or "").strip()
    location = (location or "").strip()
    budget_str = (budget or "").strip()
    if not movie_title or not location or not budget_str:
        return _dumps({
            "error": (
                "All of 'movie_title', 'location' and 'budget' are required. "
                "Example: check_availability_within_budget({\"movie_title\": "
                "\"Avatar: Fire and Ash\", \"location\": \"India\", "
                "\"budget\": \"500 INR\"})"
            )
        })
    match = re.search(r"(\d+(?:\.\d+)?)\s*([A-Za-z]{3})?", budget_str)
    if not match:
        return _dumps({
            "error": (
                f"Could not read budget '{budget_str}'. "
                "Use a format like '500 INR', '20 USD', or '15'."
            )
        })
    amount = float(match.group(1))
    currency = (match.group(2) or "").upper()

    availability = web_search(f'"{movie_title}" where to watch {location}')
    prices = web_search(f"{location} movie ticket price OR streaming subscription price")

    if "error" in availability and "error" in prices:
        return _dumps({
            "error": (
                f"Could not gather availability or price data for '{movie_title}' "
                f"in '{location}': {availability['error']}"
            )
        })
    return _dumps({
        "movie": movie_title,
        "location": location,
        "budget": {"amount": amount, "currency": currency},
        "availability": availability.get("results", availability.get("error")),
        "price_info": prices.get("results", prices.get("error")),
    })


tools = {
    "get_release_date": get_release_date,
    "find_upcoming_movies": find_upcoming_movies,
    "check_availability": check_availability,
    "check_availability_within_budget": check_availability_within_budget,
}

# Schemas injected into the system prompt (assignment Part 6).
TOOL_SCHEMAS = {
    "get_release_date": {
        "description": (
            "Get the release date (theatrical and/or streaming) of a specific "
            "movie by searching the web."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "movie_title": {
                    "type": "string",
                    "description": "Full official title of the movie.",
                }
            },
            "required": ["movie_title"],
        },
        "example": (
            '{"tool_name": "get_release_date", '
            '"tool_arguments": {"movie_title": "Avengers: Doomsday"}}'
        ),
    },
    "find_upcoming_movies": {
        "description": (
            "Find upcoming movies of a given genre releasing around a date "
            "(defaults to today). Use the returned snippets and the as_of date "
            "to decide which is closest to today."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "genre": {
                    "type": "string",
                    "description": (
                        "Movie genre, e.g. action, comedy, horror, sci-fi, "
                        "animation, thriller."
                    ),
                },
                "as_of_date": {
                    "type": "string",
                    "description": (
                        "Optional reference date, e.g. 'December 2026'. "
                        "Defaults to today."
                    ),
                },
            },
            "required": ["genre"],
        },
        "example": (
            '{"tool_name": "find_upcoming_movies", '
            '"tool_arguments": {"genre": "sci-fi"}}'
        ),
    },
    "check_availability": {
        "description": (
            "Find where a movie is available (streaming platform / cinemas) "
            "in the user's location."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "movie_title": {
                    "type": "string",
                    "description": "Full official title of the movie.",
                },
                "location": {
                    "type": "string",
                    "description": (
                        "City or country the user is in, e.g. 'India', "
                        "'Mumbai', 'United States'."
                    ),
                },
            },
            "required": ["movie_title", "location"],
        },
        "example": (
            '{"tool_name": "check_availability", "tool_arguments": '
            '{"movie_title": "The Odyssey", "location": "India"}}'
        ),
    },
    "check_availability_within_budget": {
        "description": (
            "Find where a movie is available in the user's location AND check "
            "whether it fits the user's budget (ticket price or streaming "
            "subscription cost)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "movie_title": {
                    "type": "string",
                    "description": "Full official title of the movie.",
                },
                "location": {
                    "type": "string",
                    "description": "City or country, e.g. 'India', 'Mumbai'.",
                },
                "budget": {
                    "type": "string",
                    "description": (
                        "User budget as a string, e.g. '500 INR', '20 USD', "
                        "or just '15'."
                    ),
                },
            },
            "required": ["movie_title", "location", "budget"],
        },
        "example": (
            '{"tool_name": "check_availability_within_budget", '
            '"tool_arguments": {"movie_title": "Avatar: Fire and Ash", '
            '"location": "India", "budget": "500 INR"}}'
        ),
    },
}
