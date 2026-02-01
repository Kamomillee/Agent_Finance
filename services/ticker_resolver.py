"""
Ticker Resolver Service - Point 2.3: Normalisation des Tickers

Ce service permet de lier automatiquement un nom d'entreprise ou un mot-clé
à un Ticker officiel ($AAPL, $TSLA, etc.).
"""

import json
import re
from pathlib import Path
from typing import Optional
from dataclasses import dataclass
import httpx
from functools import lru_cache

from core.config import get_settings


@dataclass
class TickerMatch:
    """Représente un ticker identifié dans un texte."""
    ticker: str
    name: str
    sector: str
    exchange: str
    country: str
    matched_keyword: str
    confidence: float  # 0.0 à 1.0


@dataclass
class TickerInfo:
    """Information complète sur un ticker."""
    ticker: str
    name: str
    sector: str
    exchange: str
    country: str
    keywords: list[str]


class TickerResolver:
    """
    Service de résolution des tickers à partir de texte.

    Permet de:
    - Scanner un texte (titre de news) et identifier les tickers mentionnés
    - Rechercher des tickers via l'API Finnhub
    - Ajouter dynamiquement de nouveaux tickers au mapping

    Exemple:
        resolver = TickerResolver()
        result = resolver.resolve_ticker("Le géant de Cupertino annonce l'iPhone 16")
        print(result)  # TickerMatch(ticker="AAPL", matched_keyword="Cupertino", ...)
    """

    def __init__(self, ticker_map_path: Optional[str] = None):
        """
        Initialise le resolver avec le fichier de mapping.

        Args:
            ticker_map_path: Chemin vers le fichier ticker_map.json.
                            Par défaut, utilise data/ticker_map.json
        """
        if ticker_map_path is None:
            # Chemin relatif au projet
            base_path = Path(__file__).parent.parent
            ticker_map_path = base_path / "data" / "ticker_map.json"

        self.ticker_map_path = Path(ticker_map_path)
        self._ticker_data: dict = {}
        self._keyword_index: dict[str, list[str]] = {}  # keyword -> [tickers]
        self._load_ticker_map()

    def _load_ticker_map(self) -> None:
        """Charge le fichier de mapping des tickers et construit l'index."""
        if not self.ticker_map_path.exists():
            raise FileNotFoundError(
                f"Fichier de mapping non trouvé: {self.ticker_map_path}"
            )

        with open(self.ticker_map_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._ticker_data = {
            entry["ticker"]: entry for entry in data.get("tickers", [])
        }

        # Construire l'index des mots-clés (insensible à la casse)
        self._keyword_index = {}
        for ticker, entry in self._ticker_data.items():
            for keyword in entry.get("keywords", []):
                keyword_lower = keyword.lower()
                if keyword_lower not in self._keyword_index:
                    self._keyword_index[keyword_lower] = []
                self._keyword_index[keyword_lower].append(ticker)

    def resolve_ticker(self, text: str) -> Optional[TickerMatch]:
        """
        Scanne un texte et renvoie le ticker le plus probable.

        Cette méthode analyse le texte pour trouver des mots-clés correspondant
        à des entreprises cotées en bourse. Elle utilise plusieurs stratégies:
        1. Recherche directe de symboles ticker ($AAPL, $TSLA)
        2. Recherche de mots-clés exacts (noms, produits, personnes)
        3. Scoring basé sur la longueur du mot-clé trouvé

        Args:
            text: Le texte à analyser (titre de news, tweet, etc.)

        Returns:
            TickerMatch si un ticker est identifié, None sinon.

        Exemple:
            >>> resolver.resolve_ticker("Elon Musk annonce le Model 3")
            TickerMatch(ticker="TSLA", matched_keyword="Model 3", ...)
        """
        if not text:
            return None

        text_lower = text.lower()
        matches: list[tuple[str, str, float]] = []  # (ticker, keyword, score)

        # 1. Recherche de symboles ticker explicites ($AAPL, $TSLA, etc.)
        ticker_pattern = r'\$([A-Z]{1,5}(?:\.[A-Z]{1,2})?)'
        explicit_tickers = re.findall(ticker_pattern, text.upper())
        for ticker in explicit_tickers:
            if ticker in self._ticker_data:
                matches.append((ticker, f"${ticker}", 1.0))  # Confiance maximale

        # 2. Recherche de mots-clés
        for keyword, tickers in self._keyword_index.items():
            # Utiliser une recherche par mot entier pour éviter les faux positifs
            # Permet de trouver "Apple" mais pas "apple" dans "pineapple"
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text_lower, re.IGNORECASE):
                # Score basé sur la longueur du mot-clé (plus long = plus spécifique)
                score = min(0.95, 0.5 + (len(keyword) / 50))
                for ticker in tickers:
                    matches.append((ticker, keyword, score))

        if not matches:
            return None

        # Trier par score décroissant et prendre le meilleur
        matches.sort(key=lambda x: (-x[2], -len(x[1])))
        best_ticker, matched_keyword, confidence = matches[0]

        entry = self._ticker_data[best_ticker]
        return TickerMatch(
            ticker=best_ticker,
            name=entry["name"],
            sector=entry["sector"],
            exchange=entry["exchange"],
            country=entry["country"],
            matched_keyword=matched_keyword,
            confidence=confidence
        )

    def resolve_all_tickers(self, text: str) -> list[TickerMatch]:
        """
        Scanne un texte et renvoie TOUS les tickers trouvés.

        Utile pour les articles mentionnant plusieurs entreprises.

        Args:
            text: Le texte à analyser

        Returns:
            Liste de TickerMatch, triée par confiance décroissante.
        """
        if not text:
            return []

        text_lower = text.lower()
        found_tickers: dict[str, tuple[str, float]] = {}  # ticker -> (keyword, score)

        # 1. Recherche de symboles ticker explicites
        ticker_pattern = r'\$([A-Z]{1,5}(?:\.[A-Z]{1,2})?)'
        explicit_tickers = re.findall(ticker_pattern, text.upper())
        for ticker in explicit_tickers:
            if ticker in self._ticker_data:
                found_tickers[ticker] = (f"${ticker}", 1.0)

        # 2. Recherche de mots-clés
        for keyword, tickers in self._keyword_index.items():
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text_lower, re.IGNORECASE):
                score = min(0.95, 0.5 + (len(keyword) / 50))
                for ticker in tickers:
                    # Garder le meilleur score pour chaque ticker
                    if ticker not in found_tickers or found_tickers[ticker][1] < score:
                        found_tickers[ticker] = (keyword, score)

        results = []
        for ticker, (matched_keyword, confidence) in found_tickers.items():
            entry = self._ticker_data[ticker]
            results.append(TickerMatch(
                ticker=ticker,
                name=entry["name"],
                sector=entry["sector"],
                exchange=entry["exchange"],
                country=entry["country"],
                matched_keyword=matched_keyword,
                confidence=confidence
            ))

        # Trier par confiance décroissante
        results.sort(key=lambda x: -x.confidence)
        return results

    def get_ticker_info(self, ticker: str) -> Optional[TickerInfo]:
        """
        Récupère les informations complètes d'un ticker.

        Args:
            ticker: Le symbole du ticker (ex: "AAPL")

        Returns:
            TickerInfo si le ticker existe, None sinon.
        """
        entry = self._ticker_data.get(ticker.upper())
        if not entry:
            return None

        return TickerInfo(
            ticker=entry["ticker"],
            name=entry["name"],
            sector=entry["sector"],
            exchange=entry["exchange"],
            country=entry["country"],
            keywords=entry.get("keywords", [])
        )

    def add_ticker(
        self,
        ticker: str,
        name: str,
        sector: str,
        exchange: str,
        country: str,
        keywords: list[str],
        persist: bool = True
    ) -> TickerInfo:
        """
        Ajoute un nouveau ticker au mapping.

        Args:
            ticker: Symbole du ticker (ex: "SPOT")
            name: Nom complet de l'entreprise
            sector: Secteur d'activité
            exchange: Place boursière (NYSE, NASDAQ, etc.)
            country: Code pays (US, FR, CN, etc.)
            keywords: Liste de mots-clés associés
            persist: Si True, sauvegarde dans le fichier JSON

        Returns:
            TickerInfo du ticker ajouté.
        """
        ticker = ticker.upper()

        entry = {
            "ticker": ticker,
            "name": name,
            "sector": sector,
            "exchange": exchange,
            "country": country,
            "keywords": keywords
        }

        # Ajouter au cache mémoire
        self._ticker_data[ticker] = entry

        # Mettre à jour l'index des mots-clés
        for keyword in keywords:
            keyword_lower = keyword.lower()
            if keyword_lower not in self._keyword_index:
                self._keyword_index[keyword_lower] = []
            if ticker not in self._keyword_index[keyword_lower]:
                self._keyword_index[keyword_lower].append(ticker)

        # Persister dans le fichier si demandé
        if persist:
            self._save_ticker_map()

        return TickerInfo(**entry)

    def _save_ticker_map(self) -> None:
        """Sauvegarde le mapping des tickers dans le fichier JSON."""
        data = {
            "version": "1.0.0",
            "last_updated": "auto",
            "description": "Mapping des tickers avec mots-clés pour la résolution automatique",
            "tickers": list(self._ticker_data.values())
        }

        with open(self.ticker_map_path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    async def search_ticker_api(self, query: str) -> list[dict]:
        """
        Recherche un ticker via l'API Finnhub.

        Permet de trouver des tickers qui ne sont pas encore dans le mapping local.

        Args:
            query: Terme de recherche (nom d'entreprise, ticker partiel, etc.)

        Returns:
            Liste de résultats avec description, displaySymbol, symbol, type.

        Exemple:
            >>> await resolver.search_ticker_api("Spotify")
            [{"description": "SPOTIFY TECHNOLOGY SA", "symbol": "SPOT", ...}]
        """
        settings = get_settings()

        if not settings.FINNHUB_API_KEY:
            raise ValueError(
                "FINNHUB_API_KEY n'est pas configurée. "
                "Ajoutez-la dans votre fichier .env"
            )

        url = f"{settings.FINNHUB_BASE_URL}/search"
        params = {
            "q": query,
            "token": settings.FINNHUB_API_KEY
        }

        async with httpx.AsyncClient() as client:
            response = await client.get(url, params=params)
            response.raise_for_status()
            data = response.json()

        return data.get("result", [])

    async def add_ticker_from_api(
        self,
        query: str,
        sector: str = "Unknown",
        additional_keywords: Optional[list[str]] = None
    ) -> Optional[TickerInfo]:
        """
        Recherche un ticker via l'API et l'ajoute au mapping.

        Méthode pratique pour ajouter dynamiquement un nouveau ticker
        en utilisant l'API Finnhub pour récupérer les informations de base.

        Args:
            query: Terme de recherche
            sector: Secteur d'activité (à fournir manuellement)
            additional_keywords: Mots-clés supplémentaires à ajouter

        Returns:
            TickerInfo si un ticker a été trouvé et ajouté, None sinon.
        """
        results = await self.search_ticker_api(query)

        if not results:
            return None

        # Prendre le premier résultat (le plus pertinent)
        best_match = results[0]

        ticker = best_match.get("symbol", "").upper()
        name = best_match.get("description", "")

        if not ticker:
            return None

        # Déterminer l'exchange à partir du type
        ticker_type = best_match.get("type", "")
        exchange = "UNKNOWN"
        country = "US"  # Par défaut

        if ".HK" in ticker:
            exchange = "HKEX"
            country = "HK"
        elif ".L" in ticker:
            exchange = "LSE"
            country = "GB"
        elif ".PA" in ticker:
            exchange = "EURONEXT"
            country = "FR"
        elif ".DE" in ticker:
            exchange = "XETRA"
            country = "DE"
        elif ticker_type == "Common Stock":
            exchange = "NYSE/NASDAQ"

        # Construire la liste de mots-clés
        keywords = [name]
        if additional_keywords:
            keywords.extend(additional_keywords)

        # Ajouter le ticker
        return self.add_ticker(
            ticker=ticker,
            name=name,
            sector=sector,
            exchange=exchange,
            country=country,
            keywords=keywords
        )

    @property
    def ticker_count(self) -> int:
        """Nombre de tickers dans le mapping."""
        return len(self._ticker_data)

    @property
    def keyword_count(self) -> int:
        """Nombre de mots-clés dans l'index."""
        return len(self._keyword_index)

    def list_tickers(self) -> list[str]:
        """Liste tous les tickers disponibles."""
        return list(self._ticker_data.keys())


# Singleton pour une utilisation facile
@lru_cache(maxsize=1)
def get_ticker_resolver() -> TickerResolver:
    """
    Retourne une instance singleton du TickerResolver.

    Utilisation:
        from services.ticker_resolver import get_ticker_resolver

        resolver = get_ticker_resolver()
        result = resolver.resolve_ticker("Apple lance un nouveau produit")
    """
    return TickerResolver()


def resolve_ticker(text: str) -> Optional[TickerMatch]:
    """
    Fonction utilitaire pour résoudre un ticker rapidement.

    Utilise le singleton TickerResolver.

    Args:
        text: Le texte à analyser

    Returns:
        TickerMatch si un ticker est identifié, None sinon.

    Exemple:
        >>> from services.ticker_resolver import resolve_ticker
        >>> result = resolve_ticker("Le géant de Cupertino dévoile l'iPhone 16")
        >>> print(f"Ticker identifié: ${result.ticker}")
        Ticker identifié: $AAPL
    """
    resolver = get_ticker_resolver()
    return resolver.resolve_ticker(text)
