"""
Market Endpoints - Real-time Price Streaming API

Endpoints pour:
- SSE streaming des prix en temps réel
- Récupération des derniers prix depuis Redis
- Gestion des abonnements aux symboles
"""

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import StreamingResponse
from sse_starlette.sse import EventSourceResponse
from pydantic import BaseModel

from services.market_stream import get_market_stream, PriceUpdate

router = APIRouter()


# ============================================================================
# Pydantic Models
# ============================================================================

class SubscribeRequest(BaseModel):
    """Requête d'abonnement à un symbole."""
    symbol: str


class StreamStatusResponse(BaseModel):
    """Réponse du statut du stream."""
    is_running: bool
    is_connected: bool
    mode: str
    subscribed_symbols: list[str]
    reconnect_count: int
    last_message_ago: float | None
    broadcast_subscribers: int


class PriceResponse(BaseModel):
    """Réponse avec les données de prix."""
    symbol: str
    price: float
    volume: float
    timestamp: float
    datetime: str
    source: str


class AllPricesResponse(BaseModel):
    """Réponse avec tous les prix."""
    prices: dict[str, float]
    count: int


# ============================================================================
# SSE Streaming Endpoint
# ============================================================================

@router.get("/stream")
async def stream_prices(
    symbols: str | None = Query(
        None,
        description="Comma-separated list of symbols to filter (e.g., AAPL,GOOGL)"
    )
):
    """
    Server-Sent Events (SSE) endpoint pour le streaming des prix en temps réel.

    Connectez-vous à cet endpoint pour recevoir les mises à jour de prix en continu.

    **Format des événements SSE:**
    ```
    event: price_update
    data: {"symbol": "AAPL", "price": 175.50, "volume": 1234, ...}

    event: keepalive
    data: {"timestamp": 1234567890.123}
    ```

    **Exemple JavaScript:**
    ```javascript
    const eventSource = new EventSource('/api/v1/market/stream');
    eventSource.onmessage = (event) => {
        const data = JSON.parse(event.data);
        console.log('Price update:', data);
    };
    ```

    **Exemple avec filtrage par symboles:**
    `/api/v1/market/stream?symbols=AAPL,GOOGL`
    """
    market_stream = get_market_stream()

    # Parse symbols filter if provided
    symbol_filter = None
    if symbols:
        symbol_filter = set(s.strip().upper() for s in symbols.split(","))

    async def event_generator():
        """Générateur d'événements SSE."""
        queue = market_stream.subscribe_to_broadcasts()

        try:
            import asyncio
            import json
            import time

            while True:
                try:
                    # Attendre une mise à jour avec timeout
                    update: PriceUpdate = await asyncio.wait_for(
                        queue.get(), timeout=30.0
                    )

                    # Filtrer par symboles si spécifié
                    if symbol_filter and update.symbol not in symbol_filter:
                        continue

                    # Yield SSE event
                    yield {
                        "event": "price_update",
                        "data": json.dumps(update.to_dict())
                    }

                except asyncio.TimeoutError:
                    # Keepalive pour maintenir la connexion
                    yield {
                        "event": "keepalive",
                        "data": json.dumps({"timestamp": time.time()})
                    }

        finally:
            market_stream.unsubscribe_from_broadcasts(queue)

    return EventSourceResponse(event_generator())


# ============================================================================
# REST Endpoints
# ============================================================================

@router.get("/status", response_model=StreamStatusResponse)
async def get_stream_status():
    """
    Retourne le statut actuel du stream de marché.

    Informations incluses:
    - État de connexion
    - Mode (mock ou finnhub)
    - Symboles suivis
    - Nombre de reconnexions
    - Temps depuis le dernier message
    """
    market_stream = get_market_stream()
    return market_stream.get_status()


@router.get("/prices", response_model=AllPricesResponse)
async def get_all_prices():
    """
    Récupère tous les derniers prix depuis Redis.

    Retourne un dictionnaire avec tous les symboles suivis et leurs prix actuels.
    """
    market_stream = get_market_stream()
    prices = await market_stream.get_all_latest_prices()

    return {
        "prices": prices,
        "count": len(prices)
    }


@router.get("/prices/{symbol}", response_model=PriceResponse)
async def get_price(symbol: str):
    """
    Récupère le dernier prix d'un symbole spécifique depuis Redis.

    Args:
        symbol: Le symbole boursier (ex: AAPL, GOOGL, MSFT)

    Returns:
        Les données de prix complètes pour le symbole
    """
    market_stream = get_market_stream()
    price = await market_stream.get_latest_price(symbol.upper())

    if price is None:
        raise HTTPException(
            status_code=404,
            detail=f"No price data found for symbol: {symbol.upper()}"
        )

    return price.to_dict()


@router.get("/prices/{symbol}/history")
async def get_price_history(
    symbol: str,
    limit: int = Query(default=100, ge=1, le=1000)
):
    """
    Récupère l'historique des prix d'un symbole depuis Redis.

    Args:
        symbol: Le symbole boursier
        limit: Nombre maximum d'entrées (default: 100, max: 1000)

    Returns:
        Liste des dernières mises à jour de prix
    """
    market_stream = get_market_stream()
    history = await market_stream.get_price_history(symbol.upper(), limit)

    return {
        "symbol": symbol.upper(),
        "history": [h.to_dict() for h in history],
        "count": len(history)
    }


# ============================================================================
# Subscription Management
# ============================================================================

@router.post("/subscribe")
async def subscribe_to_symbol(request: SubscribeRequest):
    """
    Ajoute un symbole aux abonnements du stream.

    Le symbole sera ajouté immédiatement et les mises à jour
    commenceront à être reçues via SSE.
    """
    market_stream = get_market_stream()
    await market_stream.subscribe(request.symbol)

    return {
        "status": "subscribed",
        "symbol": request.symbol.upper(),
        "subscribed_symbols": list(market_stream.state.subscribed_symbols)
    }


@router.post("/unsubscribe")
async def unsubscribe_from_symbol(request: SubscribeRequest):
    """
    Retire un symbole des abonnements du stream.
    """
    market_stream = get_market_stream()
    await market_stream.unsubscribe(request.symbol)

    return {
        "status": "unsubscribed",
        "symbol": request.symbol.upper(),
        "subscribed_symbols": list(market_stream.state.subscribed_symbols)
    }


# ============================================================================
# Stream Control (Admin)
# ============================================================================

@router.post("/start")
async def start_stream(
    symbols: str | None = Query(
        None,
        description="Comma-separated list of symbols to stream"
    )
):
    """
    Démarre le stream de marché.

    Par défaut, suit: AAPL, GOOGL, MSFT, AMZN, META

    **Note:** Cette action est idempotente. Si le stream est déjà en cours,
    il ne sera pas redémarré.
    """
    market_stream = get_market_stream()

    symbol_list = None
    if symbols:
        symbol_list = [s.strip().upper() for s in symbols.split(",")]

    await market_stream.start(symbol_list)

    return {
        "status": "started",
        "mode": "mock" if market_stream._use_mock else "finnhub",
        "subscribed_symbols": list(market_stream.state.subscribed_symbols)
    }


@router.post("/stop")
async def stop_stream():
    """
    Arrête le stream de marché.

    Toutes les connexions SSE seront fermées.
    """
    market_stream = get_market_stream()
    await market_stream.stop()

    return {
        "status": "stopped"
    }
