"""
Personal Investment Dashboard — OpenAPI Source Definitions (Lab 5)

Stub FastAPI application defining the REST routes, request/response models,
validation rules, Bearer authentication, unified error schema, and OpenAPI
examples for the Personal Investment Dashboard.

All handlers are stubs (marked clearly with `# STUB`) for OpenAPI contract
generation and inspection.
"""

from datetime import date, datetime
from decimal import Decimal
from enum import Enum
from typing import Any, List, Optional

from fastapi import Depends, FastAPI, Path, Query, Request, Response, Security, status
from fastapi.exceptions import RequestValidationError
from fastapi.openapi.utils import get_openapi
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# App & Security Configuration
# ---------------------------------------------------------------------------

bearer_scheme = HTTPBearer(
    scheme_name="BearerAuth",
    description="JWT access token issued by the external Identity Provider.",
    auto_error=True,
)

app = FastAPI(
    title="Personal Investment Dashboard API",
    version="1.0.0",
    description=(
        "HTTP API for market overview, trending stocks, stock detail & daily EOD "
        "price history, and private user watchlist management."
    ),
    servers=[
        {
            "url": "https://api.pid-dashboard.example.com",
            "description": "Production API gateway (TLS terminated at L7 Load Balancer)",
        }
    ],
)


@app.exception_handler(RequestValidationError)
def validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    """Return unified ErrorResponse with HTTP 400 instead of FastAPI's default 422."""
    details = [
        {
            "field": ".".join(str(loc) for loc in err.get("loc", []) if loc not in ("query", "path", "body")),
            "issue": err.get("msg", "Invalid value"),
        }
        for err in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_400_BAD_REQUEST,
        content={
            "error": {
                "code": "VALIDATION_ERROR",
                "message": "Invalid input parameters.",
                "details": details,
            }
        },
    )


def custom_openapi() -> dict[str, Any]:
    """Generate OpenAPI schema using HTTP 400 + ErrorResponse (removing default 422)."""
    if app.openapi_schema:
        return app.openapi_schema
    schema = get_openapi(
        title=app.title,
        version=app.version,
        description=app.description,
        routes=app.routes,
        servers=app.servers,
    )
    for path_item in schema.get("paths", {}).values():
        for operation in path_item.values():
            if isinstance(operation, dict) and "responses" in operation:
                operation["responses"].pop("422", None)
    schemas = schema.get("components", {}).get("schemas", {})
    schemas.pop("HTTPValidationError", None)
    schemas.pop("ValidationError", None)
    app.openapi_schema = schema
    return app.openapi_schema


app.openapi = custom_openapi  # type: ignore[method-assign]


def get_current_user_id(
    credentials: HTTPAuthorizationCredentials = Security(bearer_scheme),
) -> str:
    """STUB: Validate Bearer JWT and extract the external user identity (`sub`)."""
    # STUB: Real implementation verifies JWT signature, exp, and iss claims.
    return "usr_01J9X7K2M4P8Q"


# ---------------------------------------------------------------------------
# Enums
# ---------------------------------------------------------------------------


class FreshnessStatus(str, Enum):
    current = "current"
    delayed = "delayed"
    unavailable = "unavailable"


class HistoryFreshnessStatus(str, Enum):
    current = "current"
    stale = "stale"
    unavailable = "unavailable"


class StockSort(str, Enum):
    trending = "trending"
    symbol = "symbol"
    change_percent = "changePercent"


class HistoryRange(str, Enum):
    m1 = "1m"
    m3 = "3m"
    m6 = "6m"
    y1 = "1y"
    y5 = "5y"


# ---------------------------------------------------------------------------
# Shared Error Model
# ---------------------------------------------------------------------------


class ErrorDetail(BaseModel):
    field: Optional[str] = Field(
        default=None,
        description="Input field or query parameter that failed validation, if applicable.",
        examples=["limit"],
    )
    issue: str = Field(
        description="Human-readable explanation of the specific problem.",
        examples=["Input should be less than or equal to 100"],
    )


class ErrorBody(BaseModel):
    code: str = Field(
        description="Machine-readable error code.",
        examples=["VALIDATION_ERROR"],
    )
    message: str = Field(
        description="Summary error message safe to display or log.",
        examples=["Invalid query parameters."],
    )
    details: List[ErrorDetail] = Field(
        default_factory=list,
        description="Optional list of field-level validation or conflict details.",
    )


class ErrorResponse(BaseModel):
    error: ErrorBody

    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "Invalid query parameters.",
                        "details": [
                            {
                                "field": "limit",
                                "issue": "Input should be less than or equal to 100",
                            }
                        ],
                    }
                }
            ]
        }
    )


ERROR_RESPONSES: dict[int | str, dict[str, Any]] = {
    400: {
        "model": ErrorResponse,
        "description": "Invalid input parameters or request body.",
        "content": {
            "application/json": {
                "example": {
                    "error": {
                        "code": "VALIDATION_ERROR",
                        "message": "Invalid query parameters.",
                        "details": [
                            {
                                "field": "limit",
                                "issue": "Input should be less than or equal to 100",
                            }
                        ],
                    }
                }
            }
        },
    },
    401: {
        "model": ErrorResponse,
        "description": "Missing or invalid Bearer authentication token.",
        "content": {
            "application/json": {
                "example": {
                    "error": {
                        "code": "UNAUTHORIZED",
                        "message": "Authentication credentials are missing or invalid.",
                        "details": [],
                    }
                }
            }
        },
    },
    429: {
        "model": ErrorResponse,
        "description": "Rate limit exceeded. Check the Retry-After response header.",
        "content": {
            "application/json": {
                "example": {
                    "error": {
                        "code": "RATE_LIMIT_EXCEEDED",
                        "message": "Too many requests. Retry after 12 seconds.",
                        "details": [],
                    }
                }
            }
        },
    },
}


# ---------------------------------------------------------------------------
# Domain & API Models (camelCase for API fields)
# ---------------------------------------------------------------------------


class QuoteSnapshot(BaseModel):
    price: Optional[Decimal] = Field(
        default=None,
        description="Latest accepted trade price in USD. Null when freshness is unavailable.",
        examples=["138.25"],
    )
    previousClose: Optional[Decimal] = Field(
        default=None,
        description="Previous trading session close price in USD.",
        examples=["134.80"],
    )
    change: Optional[Decimal] = Field(
        default=None,
        description="Derived absolute price change (price - previousClose).",
        examples=["3.45"],
    )
    changePercent: Optional[Decimal] = Field(
        default=None,
        description="Derived percentage change ((price - previousClose) / previousClose * 100).",
        examples=["2.56"],
    )
    volume: Optional[int] = Field(
        default=None,
        ge=0,
        description="Latest accepted cumulative trading volume for the session.",
        examples=[48210500],
    )
    providerTime: Optional[datetime] = Field(
        default=None,
        description="Timestamp reported by the Market Data Provider when the quote was observed (UTC).",
        examples=["2026-11-18T14:25:00Z"],
    )
    freshness: FreshnessStatus = Field(
        description=(
            "Derived Bounded Staleness state: current (<= 16 min), "
            "delayed (16-30 min), unavailable (> 30 min or missing)."
        ),
        examples=["current"],
    )


class StockSummary(BaseModel):
    symbol: str = Field(
        description="Unique uppercase ticker symbol.",
        examples=["NVDA"],
    )
    name: str = Field(
        description="Official company name.",
        examples=["NVIDIA Corporation"],
    )
    exchange: str = Field(
        description="Primary listing exchange code.",
        examples=["NASDAQ"],
    )
    sector: str = Field(
        description="GICS sector classification.",
        examples=["Technology"],
    )
    currency: str = Field(
        description="ISO 4217 quote currency code.",
        examples=["USD"],
    )
    active: bool = Field(
        description="Whether the stock is actively tracked in the catalog.",
        examples=[True],
    )
    quote: QuoteSnapshot


class StockListResponse(BaseModel):
    items: List[StockSummary] = Field(
        description="Bounded page of matching stocks.",
    )
    nextCursor: Optional[str] = Field(
        default=None,
        description="Opaque cursor for the next page, or null when no more items exist.",
        examples=["eyJzb3J0IjoidHJlbmRpbmciLCJvZmZzZXQiOjIwfQ=="],
    )
    totalMatched: int = Field(
        ge=0,
        description="Derived count of stocks matching the active filters.",
        examples=[142],
    )


class StockDetailResponse(BaseModel):
    symbol: str = Field(examples=["NVDA"])
    name: str = Field(examples=["NVIDIA Corporation"])
    exchange: str = Field(examples=["NASDAQ"])
    sector: str = Field(examples=["Technology"])
    industry: Optional[str] = Field(
        default=None,
        description="Specific industry sub-classification, if available.",
        examples=["Semiconductors"],
    )
    currency: str = Field(examples=["USD"])
    active: bool = Field(examples=[True])
    quote: QuoteSnapshot


class DailyPriceBar(BaseModel):
    tradingDate: date = Field(
        description="Market trading date (YYYY-MM-DD).",
        examples=["2026-11-17"],
    )
    open: Decimal = Field(examples=["135.10"])
    high: Decimal = Field(examples=["139.00"])
    low: Decimal = Field(examples=["134.20"])
    close: Decimal = Field(examples=["138.25"])
    volume: int = Field(ge=0, examples=[48210500])


class DailyPriceHistoryResponse(BaseModel):
    symbol: str = Field(examples=["NVDA"])
    range: HistoryRange = Field(examples=["1y"])
    freshness: HistoryFreshnessStatus = Field(
        description="Derived SWR freshness: current (<= 1h), stale (<= 24h), unavailable (> 24h).",
        examples=["current"],
    )
    lastSyncedAt: Optional[datetime] = Field(
        default=None,
        description="UTC timestamp when history was last synced from the provider.",
        examples=["2026-11-18T14:00:00Z"],
    )
    bars: List[DailyPriceBar]
    nextCursor: Optional[str] = Field(
        default=None,
        description="Opaque cursor for older bars if paginated, or null when complete.",
        examples=[None],
    )


class WatchlistItemSummary(BaseModel):
    symbol: str = Field(examples=["NVDA"])
    name: str = Field(examples=["NVIDIA Corporation"])
    exchange: str = Field(examples=["NASDAQ"])
    active: bool = Field(examples=[True])
    addedAt: datetime = Field(
        description="Server-recorded UTC timestamp when the stock was added to the watchlist.",
        examples=["2026-11-18T14:30:12Z"],
    )
    quote: QuoteSnapshot


class WatchlistResponse(BaseModel):
    watchlistId: str = Field(
        description="Unique identifier of the user's private watchlist.",
        examples=["wl_01J9X7K9R2T4V"],
    )
    itemCount: int = Field(
        ge=0,
        description="Derived total number of stocks currently in the watchlist.",
        examples=[1],
    )
    items: List[WatchlistItemSummary]
    nextCursor: Optional[str] = Field(
        default=None,
        description="Opaque cursor for the next page, or null when at the end.",
        examples=[None],
    )


class AddWatchlistItemRequest(BaseModel):
    symbol: str = Field(
        min_length=1,
        max_length=10,
        pattern=r"^[A-Za-z]{1,5}(\.[A-Za-z]{1,2})?$",
        description="Ticker symbol of an active stock to add (server normalizes to uppercase).",
        examples=["NVDA"],
    )


class WatchlistItemCreatedResponse(BaseModel):
    watchlistId: str = Field(examples=["wl_01J9X7K9R2T4V"])
    symbol: str = Field(examples=["NVDA"])
    addedAt: datetime = Field(examples=["2026-11-18T14:30:12Z"])


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@app.get(
    "/v1/stocks",
    response_model=StockListResponse,
    tags=["Market Data"],
    summary="List, filter, search, and browse trending stocks",
    responses={
        **ERROR_RESPONSES,
        200: {
            "description": "A bounded page of stocks matching the query (or an empty list).",
            "content": {
                "application/json": {
                    "examples": {
                        "filteredTrendingPage": {
                            "summary": "Filtered page (Technology, sorted by trending)",
                            "value": {
                                "items": [
                                    {
                                        "symbol": "NVDA",
                                        "name": "NVIDIA Corporation",
                                        "exchange": "NASDAQ",
                                        "sector": "Technology",
                                        "currency": "USD",
                                        "active": True,
                                        "quote": {
                                            "price": "138.25",
                                            "previousClose": "134.80",
                                            "change": "3.45",
                                            "changePercent": "2.56",
                                            "volume": 48210500,
                                            "providerTime": "2026-11-18T14:25:00Z",
                                            "freshness": "current",
                                        },
                                    }
                                ],
                                "nextCursor": "eyJzb3J0IjoidHJlbmRpbmciLCJvZmZzZXQiOjF9",
                                "totalMatched": 42,
                            },
                        },
                        "emptyResult": {
                            "summary": "Empty result (no stocks match query)",
                            "value": {
                                "items": [],
                                "nextCursor": None,
                                "totalMatched": 0,
                            },
                        },
                    }
                }
            },
        },
    },
)
def list_stocks(
    q: Optional[str] = Query(
        default=None,
        min_length=1,
        max_length=64,
        description="Case-insensitive search prefix/substring on stock symbol or company name.",
        examples=["NVIDIA"],
    ),
    sector: Optional[str] = Query(
        default=None,
        max_length=64,
        description="Filter by GICS sector name.",
        examples=["Technology"],
    ),
    exchange: Optional[str] = Query(
        default=None,
        max_length=16,
        description="Filter by exchange code (e.g., NASDAQ, NYSE).",
        examples=["NASDAQ"],
    ),
    active: bool = Query(
        default=True,
        description="Filter by active catalog status.",
    ),
    sort: StockSort = Query(
        default=StockSort.trending,
        description="Sort order: trending (by |changePercent| * volume_rank), symbol, or changePercent.",
    ),
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of items to return per page (1..100).",
    ),
    cursor: Optional[str] = Query(
        default=None,
        description="Opaque pagination cursor from a previous response.",
    ),
    _user_id: str = Depends(get_current_user_id),
) -> StockListResponse:
    """STUB: Query read replicas for filtered/sorted stock catalog and latest quotes."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")


@app.get(
    "/v1/stocks/{symbol}",
    response_model=StockDetailResponse,
    tags=["Market Data"],
    summary="Get stock details and latest accepted price",
    responses={
        **ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "Stock symbol does not exist in the catalog.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "STOCK_NOT_FOUND",
                            "message": "Stock 'UNKNOWN' was not found.",
                            "details": [],
                        }
                    }
                }
            },
        },
    },
)
def get_stock_detail(
    symbol: str = Path(
        min_length=1,
        max_length=10,
        pattern=r"^[A-Za-z]{1,5}(\.[A-Za-z]{1,2})?$",
        description="Ticker symbol (case-insensitive, normalized to uppercase).",
        examples=["NVDA"],
    ),
    _user_id: str = Depends(get_current_user_id),
) -> StockDetailResponse:
    """STUB: Read stock reference metadata and latest accepted quote from Redis L2 / Read Replicas."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")


@app.get(
    "/v1/stocks/{symbol}/prices/daily",
    response_model=DailyPriceHistoryResponse,
    tags=["Market Data"],
    summary="Get daily EOD price history for a stock",
    responses={
        **ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "Stock symbol does not exist in the catalog.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "STOCK_NOT_FOUND",
                            "message": "Stock 'UNKNOWN' was not found.",
                            "details": [],
                        }
                    }
                }
            },
        },
    },
)
def get_stock_daily_history(
    symbol: str = Path(
        min_length=1,
        max_length=10,
        pattern=r"^[A-Za-z]{1,5}(\.[A-Za-z]{1,2})?$",
        description="Ticker symbol.",
        examples=["NVDA"],
    ),
    range: HistoryRange = Query(
        default=HistoryRange.y1,
        description="Predefined lookback window up to 5 years.",
    ),
    limit: int = Query(
        default=252,
        ge=1,
        le=1260,
        description="Maximum number of daily bars per page (default 252 = ~1 trading year, max 1260 = 5y).",
    ),
    cursor: Optional[str] = Query(
        default=None,
        description="Opaque pagination cursor for older bars.",
    ),
    _user_id: str = Depends(get_current_user_id),
) -> DailyPriceHistoryResponse:
    """STUB: Read EOD OHLCV bars from Redis L2 (SWR) or Read Replicas."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")


@app.get(
    "/v1/watchlist",
    response_model=WatchlistResponse,
    tags=["Watchlist"],
    summary="Read the authenticated user's private watchlist",
    responses={
        **ERROR_RESPONSES,
        200: {
            "description": "Private watchlist owned by the authenticated user.",
            "content": {
                "application/json": {
                    "examples": {
                        "populatedWatchlist": {
                            "summary": "Watchlist with one tracked stock",
                            "value": {
                                "watchlistId": "wl_01J9X7K9R2T4V",
                                "itemCount": 1,
                                "items": [
                                    {
                                        "symbol": "NVDA",
                                        "name": "NVIDIA Corporation",
                                        "exchange": "NASDAQ",
                                        "active": True,
                                        "addedAt": "2026-11-18T14:30:12Z",
                                        "quote": {
                                            "price": "138.25",
                                            "previousClose": "134.80",
                                            "change": "3.45",
                                            "changePercent": "2.56",
                                            "volume": 48210500,
                                            "providerTime": "2026-11-18T14:25:00Z",
                                            "freshness": "current",
                                        },
                                    }
                                ],
                                "nextCursor": None,
                            },
                        },
                        "emptyWatchlist": {
                            "summary": "Empty watchlist for a new user",
                            "value": {
                                "watchlistId": "wl_01J9X7K9R2T4V",
                                "itemCount": 0,
                                "items": [],
                                "nextCursor": None,
                            },
                        },
                    }
                }
            },
        },
    },
)
def get_watchlist(
    limit: int = Query(
        default=20,
        ge=1,
        le=100,
        description="Maximum number of watchlist items per page (1..100).",
    ),
    cursor: Optional[str] = Query(
        default=None,
        description="Opaque pagination cursor.",
    ),
    _user_id: str = Depends(get_current_user_id),
) -> WatchlistResponse:
    """STUB: Read private watchlist owned by `_user_id` (Read-Your-Own-Writes via Write Leader)."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")


@app.post(
    "/v1/watchlist/items",
    response_model=WatchlistItemCreatedResponse,
    status_code=status.HTTP_201_CREATED,
    tags=["Watchlist"],
    summary="Add a stock to the authenticated user's private watchlist",
    responses={
        **ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "Stock symbol does not exist or is inactive.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "STOCK_NOT_FOUND",
                            "message": "Stock 'UNKNOWN' was not found.",
                            "details": [],
                        }
                    }
                }
            },
        },
        409: {
            "model": ErrorResponse,
            "description": "Stock is already present in the user's watchlist.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "WATCHLIST_ITEM_EXISTS",
                            "message": "Stock 'NVDA' is already in your watchlist.",
                            "details": [],
                        }
                    }
                }
            },
        },
    },
)
def add_watchlist_item(
    body: AddWatchlistItemRequest,
    _user_id: str = Depends(get_current_user_id),
) -> WatchlistItemCreatedResponse:
    """STUB: Insert stock into the private watchlist owned by `_user_id` on Write Leader."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")


@app.delete(
    "/v1/watchlist/items/{symbol}",
    status_code=status.HTTP_204_NO_CONTENT,
    tags=["Watchlist"],
    summary="Remove a stock from the authenticated user's private watchlist",
    responses={
        **ERROR_RESPONSES,
        404: {
            "model": ErrorResponse,
            "description": "Stock is not in the authenticated user's watchlist.",
            "content": {
                "application/json": {
                    "example": {
                        "error": {
                            "code": "WATCHLIST_ITEM_NOT_FOUND",
                            "message": "Stock 'NVDA' was not found in your watchlist.",
                            "details": [],
                        }
                    }
                }
            },
        },
    },
)
def remove_watchlist_item(
    symbol: str = Path(
        min_length=1,
        max_length=10,
        pattern=r"^[A-Za-z]{1,5}(\.[A-Za-z]{1,2})?$",
        description="Ticker symbol to remove from the user's watchlist.",
        examples=["NVDA"],
    ),
    _user_id: str = Depends(get_current_user_id),
) -> Response:
    """STUB: Delete stock from the private watchlist owned by `_user_id` on Write Leader."""
    raise NotImplementedError("STUB: endpoint defined for OpenAPI contract generation")
