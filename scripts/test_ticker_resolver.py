#!/usr/bin/env python3
"""
Script de démonstration du Ticker Resolver
==========================================

Ce script montre comment utiliser le service de normalisation des tickers
pour identifier automatiquement les entreprises mentionnées dans du texte.

Usage:
    python scripts/test_ticker_resolver.py

Exemples testés:
    - "Le géant de Cupertino" -> $AAPL
    - "Elon Musk annonce des nouveautés pour le Model 3" -> $TSLA
    - Articles multi-tickers
"""

import json
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Optional


@dataclass
class TickerMatch:
    """Représente un ticker identifié dans un texte."""
    ticker: str
    name: str
    sector: str
    exchange: str
    country: str
    matched_keyword: str
    confidence: float


class TickerResolverDemo:
    """Version standalone du TickerResolver pour les tests."""

    def __init__(self):
        base_path = Path(__file__).parent.parent
        ticker_map_path = base_path / "data" / "ticker_map.json"

        with open(ticker_map_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._ticker_data = {
            entry["ticker"]: entry for entry in data.get("tickers", [])
        }

        self._keyword_index = {}
        for ticker, entry in self._ticker_data.items():
            for keyword in entry.get("keywords", []):
                keyword_lower = keyword.lower()
                if keyword_lower not in self._keyword_index:
                    self._keyword_index[keyword_lower] = []
                self._keyword_index[keyword_lower].append(ticker)

    def resolve_ticker(self, text: str) -> Optional[TickerMatch]:
        """Scanne un texte et renvoie le ticker le plus probable."""
        if not text:
            return None

        text_lower = text.lower()
        matches = []

        # Recherche de symboles ticker explicites
        ticker_pattern = r'\$([A-Z]{1,5}(?:\.[A-Z]{1,2})?)'
        explicit_tickers = re.findall(ticker_pattern, text.upper())
        for ticker in explicit_tickers:
            if ticker in self._ticker_data:
                matches.append((ticker, f"${ticker}", 1.0))

        # Recherche de mots-clés
        for keyword, tickers in self._keyword_index.items():
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text_lower, re.IGNORECASE):
                score = min(0.95, 0.5 + (len(keyword) / 50))
                for ticker in tickers:
                    matches.append((ticker, keyword, score))

        if not matches:
            return None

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
        """Scanne un texte et renvoie TOUS les tickers trouvés."""
        if not text:
            return []

        text_lower = text.lower()
        found_tickers = {}

        # Recherche de symboles ticker explicites
        ticker_pattern = r'\$([A-Z]{1,5}(?:\.[A-Z]{1,2})?)'
        explicit_tickers = re.findall(ticker_pattern, text.upper())
        for ticker in explicit_tickers:
            if ticker in self._ticker_data:
                found_tickers[ticker] = (f"${ticker}", 1.0)

        # Recherche de mots-clés
        for keyword, tickers in self._keyword_index.items():
            pattern = r'\b' + re.escape(keyword) + r'\b'
            if re.search(pattern, text_lower, re.IGNORECASE):
                score = min(0.95, 0.5 + (len(keyword) / 50))
                for ticker in tickers:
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

        results.sort(key=lambda x: -x.confidence)
        return results

    @property
    def ticker_count(self) -> int:
        return len(self._ticker_data)

    @property
    def keyword_count(self) -> int:
        return len(self._keyword_index)


def print_header(title: str) -> None:
    """Affiche un header formaté."""
    print("\n" + "=" * 60)
    print(f"  {title}")
    print("=" * 60)


def print_result(text: str, result: Optional[TickerMatch]) -> None:
    """Affiche le résultat d'une résolution de ticker."""
    print(f"\nTexte: \"{text}\"")
    if result:
        print(f"  -> Ticker: ${result.ticker} ({result.name})")
        print(f"     Secteur: {result.sector}")
        print(f"     Mot-cle: \"{result.matched_keyword}\" | Confiance: {result.confidence:.0%}")
    else:
        print("  -> Aucun ticker identifie")


def main():
    """Fonction principale de démonstration."""
    print_header("DEMONSTRATION DU TICKER RESOLVER")

    # Initialiser le resolver
    resolver = TickerResolverDemo()
    print(f"\nBase de donnees chargee:")
    print(f"  - {resolver.ticker_count} tickers")
    print(f"  - {resolver.keyword_count} mots-cles indexes")

    # ========================================
    # TEST 1: Résolution basique par mot-clé
    # ========================================
    print_header("Test 1: Resolution par mot-cle")

    test_cases = [
        # Le fameux exemple "géant de Cupertino"
        "Le geant de Cupertino devoile ses nouveaux produits",

        # Test Elon Musk / Tesla
        "Elon Musk annonce des nouveautes pour le Model 3",

        # Test par nom de produit
        "Les ventes de l'iPhone 15 depassent les attentes",

        # Test NVIDIA
        "La puce H100 de NVIDIA domine le marche de l'IA",

        # Test par nom de personne
        "Warren Buffett vend une partie de ses actions",

        # Test entreprise chinoise
        "WeChat atteint un nouveau record d'utilisateurs",

        # Test cloud/tech
        "Azure de Microsoft gagne des parts de marche face a AWS",

        # Test sans ticker
        "La meteo sera ensoleillee demain",
    ]

    for text in test_cases:
        result = resolver.resolve_ticker(text)
        print_result(text, result)

    # ========================================
    # TEST 2: Résolution avec symbole explicite
    # ========================================
    print_header("Test 2: Symboles ticker explicites ($AAPL, $TSLA)")

    explicit_tests = [
        "$AAPL en hausse de 3% apres les resultats",
        "Les analystes recommandent $NVDA pour 2024",
        "$TSLA et $AAPL dominent les echanges du jour",
    ]

    for text in explicit_tests:
        result = resolver.resolve_ticker(text)
        print_result(text, result)

    # ========================================
    # TEST 3: Articles mentionnant plusieurs entreprises
    # ========================================
    print_header("Test 3: Articles multi-tickers")

    multi_ticker_article = """
    La guerre des geants de la tech continue. Apple et Microsoft
    se disputent la premiere place, tandis que NVIDIA profite de
    la vague de l'intelligence artificielle. Amazon et Google
    renforcent leurs positions dans le cloud.
    """

    print(f"\nArticle analyse:")
    print(f"  \"{multi_ticker_article.strip()[:80]}...\"")

    all_tickers = resolver.resolve_all_tickers(multi_ticker_article)
    print(f"\n  {len(all_tickers)} tickers identifies:")
    for match in all_tickers:
        print(f"    - ${match.ticker} ({match.name}) via \"{match.matched_keyword}\"")

    # ========================================
    # RÉSUMÉ
    # ========================================
    print_header("RESUME")
    print(f"""
  Le Ticker Resolver est operationnel!

  - {resolver.ticker_count} tickers dans la base
  - {resolver.keyword_count} mots-cles indexes
  - Resolution par mots-cles (noms, produits, personnes)
  - Resolution par symboles explicites ($AAPL, $TSLA)
  - Support multi-tickers par article
  - Ajout dynamique de nouveaux tickers

  Prochaine etape: Integrer l'API Finnhub pour la recherche
  de tickers en temps reel (necessite FINNHUB_API_KEY dans .env)
    """)


if __name__ == "__main__":
    main()
