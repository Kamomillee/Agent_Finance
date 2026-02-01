"""
Market Stream Service - Real-time Price Streaming

Ce module gère la connexion WebSocket aux flux de prix en temps réel (Finnhub)
avec support pour:
- Mode Mock (pour développement sans clé API)
- Heartbeat automatique
- Auto-reconnexion en cas de déconnexion
- Stockage des prix dans Redis
- Broadcasting vers le frontend via SSE
"""

import asyncio
import json
import logging
import random
import time
from dataclasses import dataclass, field
from datetime import datetime
from typing import AsyncGenerator, Callable

import websockets
from websockets.exceptions import ConnectionClosed, WebSocketException

from core.config import get_settings
from core.redis import get_redis

logger = logging.getLogger(__name__)
settings = get_settings()


# ============================================================================
# Data Classes
# ============================================================================

@dataclass
class PriceUpdate:
    """Représente une mise à jour de prix."""
    symbol: str
    price: float
    volume: float
    timestamp: float
    source: str = "finnhub"  # "finnhub" ou "mock"

    def to_dict(self) -> dict:
        return {
            "symbol": self.symbol,
            "price": self.price,
            "volume": self.volume,
            "timestamp": self.timestamp,
            "datetime": datetime.fromtimestamp(self.timestamp).isoformat(),
            "source": self.source,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict())


@dataclass
class StreamState:
    """État du stream de marché."""
    is_connected: bool = False
    is_running: bool = False
    last_heartbeat: float = 0
    last_message: float = 0
    reconnect_count: int = 0
    subscribed_symbols: set = field(default_factory=set)


# ============================================================================
# Redis Keys for Price Storage
# ============================================================================

class RedisKeys:
    """Clés Redis pour le stockage des prix."""

    @staticmethod
    def price_key(symbol: str) -> str:
        """Clé pour le prix actuel d'un symbole."""
        return f"market:price:{symbol.upper()}"

    @staticmethod
    def price_history_key(symbol: str) -> str:
        """Clé pour l'historique des prix (liste)."""
        return f"market:history:{symbol.upper()}"

    @staticmethod
    def all_prices_key() -> str:
        """Clé pour tous les prix (hash)."""
        return "market:prices:all"


# ============================================================================
# Market Stream Service
# ============================================================================

class MarketStreamService:
    """
    Service de streaming des prix de marché en temps réel.

    Fonctionnalités:
    - Connexion WebSocket à Finnhub ou mode Mock
    - Heartbeat et Auto-Reconnect
    - Stockage Redis des prix
    - Broadcasting vers les clients connectés
    """

    def __init__(self):
        self.state = StreamState()
        self._websocket = None
        self._heartbeat_task: asyncio.Task | None = None
        self._stream_task: asyncio.Task | None = None
        self._mock_task: asyncio.Task | None = None

        # Callbacks pour notifier les subscribers
        self._price_callbacks: list[Callable[[PriceUpdate], None]] = []

        # Queue pour le broadcasting SSE
        self._broadcast_queues: list[asyncio.Queue] = []

        # Configuration
        self._use_mock = settings.MARKET_STREAM_USE_MOCK or not settings.FINNHUB_API_KEY
        self._reconnect_delay = settings.MARKET_STREAM_RECONNECT_DELAY
        self._heartbeat_interval = settings.MARKET_STREAM_HEARTBEAT_INTERVAL

    # ------------------------------------------------------------------------
    # Connection Management
    # ------------------------------------------------------------------------

    async def start(self, symbols: list[str] | None = None) -> None:
        """
        Démarre le stream de prix.

        Args:
            symbols: Liste des symboles à suivre (ex: ["AAPL", "GOOGL", "MSFT"])
        """
        if self.state.is_running:
            logger.warning("Market stream is already running")
            return

        default_symbols = ["AAPL", "GOOGL", "MSFT", "AMZN", "META"]
        symbols_to_subscribe = symbols or default_symbols
        self.state.subscribed_symbols = set(s.upper() for s in symbols_to_subscribe)
        self.state.is_running = True

        logger.info(f"Starting market stream for symbols: {self.state.subscribed_symbols}")
        logger.info(f"Mode: {'MOCK' if self._use_mock else 'FINNHUB LIVE'}")

        if self._use_mock:
            self._mock_task = asyncio.create_task(self._run_mock_stream())
        else:
            self._stream_task = asyncio.create_task(self._run_finnhub_stream())

    async def stop(self) -> None:
        """Arrête le stream de prix."""
        logger.info("Stopping market stream...")
        self.state.is_running = False

        # Cancel tasks
        for task in [self._heartbeat_task, self._stream_task, self._mock_task]:
            if task and not task.done():
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        # Close WebSocket
        if self._websocket:
            await self._websocket.close()
            self._websocket = None

        self.state.is_connected = False
        logger.info("Market stream stopped")

    # ------------------------------------------------------------------------
    # Finnhub WebSocket Stream
    # ------------------------------------------------------------------------

    async def _run_finnhub_stream(self) -> None:
        """Boucle principale de connexion Finnhub avec auto-reconnect."""
        while self.state.is_running:
            try:
                await self._connect_finnhub()
            except Exception as e:
                logger.error(f"Finnhub connection error: {e}")
                self.state.is_connected = False

                if self.state.is_running:
                    self.state.reconnect_count += 1
                    logger.info(
                        f"Reconnecting in {self._reconnect_delay}s... "
                        f"(attempt #{self.state.reconnect_count})"
                    )
                    await asyncio.sleep(self._reconnect_delay)

    async def _connect_finnhub(self) -> None:
        """Établit la connexion WebSocket à Finnhub."""
        ws_url = f"{settings.FINNHUB_WS_URL}?token={settings.FINNHUB_API_KEY}"

        logger.info("Connecting to Finnhub WebSocket...")

        async with websockets.connect(ws_url) as websocket:
            self._websocket = websocket
            self.state.is_connected = True
            self.state.last_heartbeat = time.time()
            logger.info("Connected to Finnhub WebSocket")

            # Subscribe to symbols
            for symbol in self.state.subscribed_symbols:
                subscribe_msg = json.dumps({"type": "subscribe", "symbol": symbol})
                await websocket.send(subscribe_msg)
                logger.debug(f"Subscribed to {symbol}")

            # Start heartbeat task
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

            # Process messages
            try:
                async for message in websocket:
                    await self._process_finnhub_message(message)
            except ConnectionClosed as e:
                logger.warning(f"WebSocket connection closed: {e}")
            finally:
                if self._heartbeat_task:
                    self._heartbeat_task.cancel()

    async def _process_finnhub_message(self, message: str) -> None:
        """Traite un message Finnhub."""
        self.state.last_message = time.time()

        try:
            data = json.loads(message)

            # Finnhub envoie des messages de type "trade" avec les données
            if data.get("type") == "trade" and "data" in data:
                for trade in data["data"]:
                    price_update = PriceUpdate(
                        symbol=trade["s"],
                        price=trade["p"],
                        volume=trade.get("v", 0),
                        timestamp=trade["t"] / 1000,  # Finnhub timestamp en ms
                        source="finnhub"
                    )
                    await self._handle_price_update(price_update)

            elif data.get("type") == "ping":
                # Répondre au ping du serveur
                self.state.last_heartbeat = time.time()
                logger.debug("Received ping from Finnhub")

        except json.JSONDecodeError as e:
            logger.error(f"Failed to parse Finnhub message: {e}")

    # ------------------------------------------------------------------------
    # Heartbeat Management
    # ------------------------------------------------------------------------

    async def _heartbeat_loop(self) -> None:
        """
        Boucle de heartbeat pour maintenir la connexion active.
        Vérifie également si la connexion est morte.
        """
        while self.state.is_running and self.state.is_connected:
            try:
                await asyncio.sleep(self._heartbeat_interval)

                # Vérifier si on a reçu des messages récemment
                time_since_message = time.time() - self.state.last_message

                if time_since_message > self._heartbeat_interval * 2:
                    logger.warning(
                        f"No messages received for {time_since_message:.0f}s, "
                        "connection may be stale"
                    )
                    # Forcer une reconnexion en fermant le websocket
                    if self._websocket:
                        await self._websocket.close()
                    break

                # Envoyer un ping si supporté
                if self._websocket and not self._use_mock:
                    try:
                        # Finnhub ne nécessite pas de ping explicite, mais on log l'état
                        logger.debug(
                            f"Heartbeat OK - Last message: {time_since_message:.1f}s ago"
                        )
                    except WebSocketException:
                        break

            except asyncio.CancelledError:
                break

    # ------------------------------------------------------------------------
    # Mock Stream (pour développement)
    # ------------------------------------------------------------------------

    async def _run_mock_stream(self) -> None:
        """
        Génère des données de prix simulées pour le développement.
        Simule des fluctuations réalistes du marché.
        """
        logger.info("Starting MOCK market stream...")

        # Prix de base pour chaque symbole
        base_prices = {
            "AAPL": 175.50,
            "GOOGL": 140.25,
            "MSFT": 378.90,
            "AMZN": 178.35,
            "META": 505.75,
            "NVDA": 875.50,
            "TSLA": 248.50,
        }

        # Prix actuels (initialisés aux prix de base)
        current_prices = {
            symbol: base_prices.get(symbol, 100.0)
            for symbol in self.state.subscribed_symbols
        }

        self.state.is_connected = True

        while self.state.is_running:
            try:
                # Simuler un délai entre les mises à jour (100-500ms)
                await asyncio.sleep(random.uniform(0.1, 0.5))

                # Choisir un symbole aléatoire
                symbol = random.choice(list(self.state.subscribed_symbols))

                # Simuler une variation de prix (-0.5% à +0.5%)
                price_change = current_prices[symbol] * random.uniform(-0.005, 0.005)
                current_prices[symbol] = max(0.01, current_prices[symbol] + price_change)

                # Créer la mise à jour
                price_update = PriceUpdate(
                    symbol=symbol,
                    price=round(current_prices[symbol], 2),
                    volume=random.randint(100, 10000),
                    timestamp=time.time(),
                    source="mock"
                )

                await self._handle_price_update(price_update)
                self.state.last_message = time.time()

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"Error in mock stream: {e}")
                await asyncio.sleep(1)

    # ------------------------------------------------------------------------
    # Price Update Handler
    # ------------------------------------------------------------------------

    async def _handle_price_update(self, update: PriceUpdate) -> None:
        """
        Traite une mise à jour de prix:
        1. Stocke dans Redis
        2. Notifie les callbacks
        3. Broadcast aux clients SSE
        """
        # 1. Stocker dans Redis
        await self._store_price_in_redis(update)

        # 2. Notifier les callbacks
        for callback in self._price_callbacks:
            try:
                if asyncio.iscoroutinefunction(callback):
                    await callback(update)
                else:
                    callback(update)
            except Exception as e:
                logger.error(f"Callback error: {e}")

        # 3. Broadcast aux queues SSE
        await self._broadcast_price_update(update)

    # ------------------------------------------------------------------------
    # Redis Integration
    # ------------------------------------------------------------------------

    async def _store_price_in_redis(self, update: PriceUpdate) -> None:
        """
        Stocke le prix dans Redis.
        - Écrase la valeur précédente pour toujours avoir le prix le plus frais
        - Stocke aussi dans un hash global pour accès rapide à tous les prix
        """
        try:
            redis = await get_redis()

            # Stocker le prix individuel (JSON complet)
            price_key = RedisKeys.price_key(update.symbol)
            await redis.set(price_key, update.to_json())

            # Stocker dans le hash global (juste le prix pour accès rapide)
            all_prices_key = RedisKeys.all_prices_key()
            await redis.hset(all_prices_key, update.symbol, str(update.price))

            # Optionnel: garder un historique limité (100 derniers prix)
            history_key = RedisKeys.price_history_key(update.symbol)
            await redis.lpush(history_key, update.to_json())
            await redis.ltrim(history_key, 0, 99)  # Garder les 100 derniers

            logger.debug(f"Stored price in Redis: {update.symbol} = ${update.price}")

        except Exception as e:
            logger.error(f"Failed to store price in Redis: {e}")

    async def get_latest_price(self, symbol: str) -> PriceUpdate | None:
        """Récupère le dernier prix depuis Redis."""
        try:
            redis = await get_redis()
            price_key = RedisKeys.price_key(symbol.upper())
            data = await redis.get(price_key)

            if data:
                price_dict = json.loads(data)
                return PriceUpdate(**{k: v for k, v in price_dict.items()
                                     if k != "datetime"})
            return None

        except Exception as e:
            logger.error(f"Failed to get price from Redis: {e}")
            return None

    async def get_all_latest_prices(self) -> dict[str, float]:
        """Récupère tous les derniers prix depuis Redis."""
        try:
            redis = await get_redis()
            all_prices_key = RedisKeys.all_prices_key()
            prices = await redis.hgetall(all_prices_key)
            return {symbol: float(price) for symbol, price in prices.items()}

        except Exception as e:
            logger.error(f"Failed to get all prices from Redis: {e}")
            return {}

    async def get_price_history(self, symbol: str, limit: int = 100) -> list[PriceUpdate]:
        """Récupère l'historique des prix depuis Redis."""
        try:
            redis = await get_redis()
            history_key = RedisKeys.price_history_key(symbol.upper())
            history_data = await redis.lrange(history_key, 0, limit - 1)

            updates = []
            for data in history_data:
                price_dict = json.loads(data)
                updates.append(PriceUpdate(**{k: v for k, v in price_dict.items()
                                              if k != "datetime"}))
            return updates

        except Exception as e:
            logger.error(f"Failed to get price history from Redis: {e}")
            return []

    # ------------------------------------------------------------------------
    # Broadcasting to Frontend (SSE)
    # ------------------------------------------------------------------------

    async def _broadcast_price_update(self, update: PriceUpdate) -> None:
        """Envoie la mise à jour à toutes les queues SSE connectées."""
        for queue in self._broadcast_queues:
            try:
                # Non-blocking put
                queue.put_nowait(update)
            except asyncio.QueueFull:
                # Queue pleine, le client ne consomme pas assez vite
                logger.warning("Broadcast queue full, dropping message")

    def subscribe_to_broadcasts(self) -> asyncio.Queue:
        """
        Crée une nouvelle queue pour recevoir les broadcasts.
        À utiliser avec SSE ou WebSocket vers le frontend.
        """
        queue = asyncio.Queue(maxsize=100)
        self._broadcast_queues.append(queue)
        logger.debug(f"New broadcast subscriber (total: {len(self._broadcast_queues)})")
        return queue

    def unsubscribe_from_broadcasts(self, queue: asyncio.Queue) -> None:
        """Retire une queue des broadcasts."""
        if queue in self._broadcast_queues:
            self._broadcast_queues.remove(queue)
            logger.debug(f"Broadcast subscriber removed (total: {len(self._broadcast_queues)})")

    async def broadcast_to_frontend(self) -> AsyncGenerator[str, None]:
        """
        Générateur async pour Server-Sent Events (SSE).

        Utilisation avec FastAPI/Starlette:
        ```python
        from sse_starlette.sse import EventSourceResponse

        @app.get("/api/v1/market/stream")
        async def stream_prices():
            return EventSourceResponse(market_stream.broadcast_to_frontend())
        ```

        Format SSE envoyé:
        - event: price_update
        - data: {"symbol": "AAPL", "price": 175.50, ...}
        """
        queue = self.subscribe_to_broadcasts()

        try:
            while True:
                try:
                    # Attendre une mise à jour avec timeout
                    update = await asyncio.wait_for(queue.get(), timeout=30.0)

                    # Format SSE
                    yield json.dumps({
                        "event": "price_update",
                        "data": update.to_dict()
                    })

                except asyncio.TimeoutError:
                    # Envoyer un keepalive pour maintenir la connexion
                    yield json.dumps({
                        "event": "keepalive",
                        "data": {"timestamp": time.time()}
                    })

        finally:
            self.unsubscribe_from_broadcasts(queue)

    # ------------------------------------------------------------------------
    # Callback Registration
    # ------------------------------------------------------------------------

    def on_price_update(self, callback: Callable[[PriceUpdate], None]) -> None:
        """Enregistre un callback pour les mises à jour de prix."""
        self._price_callbacks.append(callback)

    def remove_price_callback(self, callback: Callable[[PriceUpdate], None]) -> None:
        """Retire un callback."""
        if callback in self._price_callbacks:
            self._price_callbacks.remove(callback)

    # ------------------------------------------------------------------------
    # Subscription Management
    # ------------------------------------------------------------------------

    async def subscribe(self, symbol: str) -> None:
        """Ajoute un symbole aux abonnements."""
        symbol = symbol.upper()
        if symbol not in self.state.subscribed_symbols:
            self.state.subscribed_symbols.add(symbol)

            if self._websocket and not self._use_mock:
                subscribe_msg = json.dumps({"type": "subscribe", "symbol": symbol})
                await self._websocket.send(subscribe_msg)

            logger.info(f"Subscribed to {symbol}")

    async def unsubscribe(self, symbol: str) -> None:
        """Retire un symbole des abonnements."""
        symbol = symbol.upper()
        if symbol in self.state.subscribed_symbols:
            self.state.subscribed_symbols.discard(symbol)

            if self._websocket and not self._use_mock:
                unsubscribe_msg = json.dumps({"type": "unsubscribe", "symbol": symbol})
                await self._websocket.send(unsubscribe_msg)

            logger.info(f"Unsubscribed from {symbol}")

    # ------------------------------------------------------------------------
    # Status & Health
    # ------------------------------------------------------------------------

    def get_status(self) -> dict:
        """Retourne l'état actuel du stream."""
        return {
            "is_running": self.state.is_running,
            "is_connected": self.state.is_connected,
            "mode": "mock" if self._use_mock else "finnhub",
            "subscribed_symbols": list(self.state.subscribed_symbols),
            "reconnect_count": self.state.reconnect_count,
            "last_message_ago": (
                time.time() - self.state.last_message
                if self.state.last_message > 0 else None
            ),
            "broadcast_subscribers": len(self._broadcast_queues),
        }


# ============================================================================
# Singleton Instance
# ============================================================================

# Instance globale du service
_market_stream_service: MarketStreamService | None = None


def get_market_stream() -> MarketStreamService:
    """Retourne l'instance singleton du MarketStreamService."""
    global _market_stream_service
    if _market_stream_service is None:
        _market_stream_service = MarketStreamService()
    return _market_stream_service


async def start_market_stream(symbols: list[str] | None = None) -> None:
    """Helper pour démarrer le stream."""
    service = get_market_stream()
    await service.start(symbols)


async def stop_market_stream() -> None:
    """Helper pour arrêter le stream."""
    service = get_market_stream()
    await service.stop()
