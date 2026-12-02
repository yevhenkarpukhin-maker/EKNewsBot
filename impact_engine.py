#!/usr/bin/env python3
"""Interpretive scenario and observed-outcome stats for historical market-news research.

Not a price-prediction ML model. No account access and no order/trade actions.
The statistical component only uses *previously observed* BTC reactions of
comparable events, and explicitly abstains on small samples.
"""
import math
import re
from dataclasses import dataclass
from statistics import median
from typing import List, Optional

UNCERTAIN = re.compile(
    r"\b(could|might|may|would|expected|expects|forecast|preview|rumou?r|"
    r"reportedly|consider(s|ing)?|plans?|weighs|warn(s|ed|ing)?|"
    r"threatens?|possible|potential|speculat(?:e|ion)|if|proposal|"
    r"sources say|analyst(?:s)? say)\b", re.I)

# Rules prioritize event specificity and opposing signals. By design, they do
# not assume predictable effects of ordinary central bank/macroeconomic data.
RULES = [
    ("tariff_relief", r"\b(tariff|trade)\b.*\b(pause|paused|suspend|suspension|truce|deal|lift|rollback|reduce|eas(?:e|ing))\b|\b(pause|suspend|lift)\b.*\btariff", "up", "Снижение торговой напряженности иногда поддерживало рисковые активы."),
    ("tariff_escalation", r"\b(tariff|import dut(?:y|ies)|trade war)\b.*\b(impos|increase|hike|rais|additional|new|retaliat|escalat|100%)|\b(impos|increase|hike|retaliat)\w*\b.*\btariff", "down", "Обострение тарифных конфликтов исторически сопровождалось уходом от риска."),
    ("crypto_hack", r"\b(hack|hacked|breach|exploit|stolen|theft|insolvenc|bankrupt)\w*\b.*\b(crypto|bitcoin|exchange|binance|ethereum|btc)|\b(binance|crypto exchange)\b.*\b(hack|breach|exploit|stolen)", "down", "Крупные инциденты на крипторынке повышали риск резких распродаж."),
    ("btc_policy_positive", r"\b(spot bitcoin etf|bitcoin etf|btc etf|strategic bitcoin reserve|crypto reserve|bitcoin reserve)\b.*\b(approv|create|establish|sign|launch|adopt)|\b(approv|establish|sign|create|launch)\w*\b.*\b(bitcoin etf|bitcoin reserve|crypto reserve)", "up", "Позитивные решения по доступу к BTC и резервам способны поддержать спрос, если это сюрприз."),
    ("crypto_policy_restrict", r"\b(crypto|bitcoin|stablecoin|exchange)\b.*\b(ban|restrict|prohibit|crackdown|suspend)\b|\b(ban|restrict|prohibit)\w*\b.*\b(crypto|bitcoin|stablecoin)", "down", "Жесткие ограничения на крипторынок могут усиливать краткосрочную осторожность."),
    ("geopolitical_deescalation", r"\b(ceasefire|peace deal|peace agreement|de.?escalat|truce|peace talks conclude)\b", "up", "Снижение геополитической напряженности иногда улучшает аппетит к риску."),
    ("geopolitical_escalation", r"\b(missile (strike|attack)|airstrike|military strikes?|war begins|invasion|attack on iran|iran attacks|strait of hormuz closed|oil blockade|shipping blockade|military operation)\b", "down", "Военная эскалация может усиливать краткосрочное избегание риска; реакция BTC непостоянна."),
    ("inflation_hot", r"\b(cpi|pce|inflation|consumer price index|producer price index|consumer prices|producer prices)\b.*\b(hotter than expected|above expectations|above forecast|surprises on upside|accelerat|unexpectedly rises|rises more than expected)", "down", "Более высокая, чем ожидалось, инфляция иногда усиливает ожидания жесткой политики."),
    ("inflation_cool", r"\b(cpi|pce|inflation|consumer price index|producer price index|consumer prices|producer prices)\b.*\b(cooler than expected|below expectations|below forecast|unexpectedly eases|slows more than expected|undershoot)", "up", "Инфляция ниже ожиданий иногда снижает ожидания будущих ставок."),
    ("fed_hawkish", r"\b(fed|fomc|federal reserve|powell)\b.*\b(unexpected rate hike|surprise rate hike|hawkish surprise|more hikes|tighten more)", "down", "Неожиданное ужесточение политики может снижать аппетит к риску."),
    ("fed_dovish", r"\b(fed|fomc|federal reserve|powell)\b.*\b(surprise rate cut|unexpected cut|dovish surprise|easier policy than expected)", "up", "Неожиданное смягчение политики может поддерживать рисковые активы."),
]


@dataclass(frozen=True)
class Scenario:
    tag: str
    direction: str  # up, down, neutral
    explanation: str
    uncertain: bool = False


def scenario(title: str, summary: str = "") -> Scenario:
    title = (title or "").strip()
    combined = (title + " " + (summary or "")[:190]).lower().replace("’", "\'")
    # Wallet movement linked to an OLD attack is not a fresh security breach.
    # Keep the event for research, but do not invent a market direction.
    if re.search(r"\b(hacker(?:'s|s')? wallet|hacked wallet|stolen funds|previous(?:ly)? hacked|hack aftermath)\b", combined):
        if re.search(r"\b(mov(?:e|es|ed|ing)|transfer(?:s|red|ring)?|recover(?:ed|y)?|seiz(?:e|ed|ure)|return(?:ed)?|trace(?:d)?|investigat(?:e|ion)|linked|administrator|freez(?:e|es|ing)|withdraw(?:n|al)?|wallet)\b", combined):
            return Scenario("crypto_wallet_transfer", "neutral", "Перевод, возврат или расследование старых средств не подтверждает нового взлома и не задаёт направление BTC.")
    if re.search(r"\b(analyst opinion|price prediction|price forecast|weekly recap|what to know|flashback|explainer)\b", combined):
        return Scenario("commentary", "neutral", "Обзор или прогноз аналитика не является новым фактом, изменяющим рынок.")
    # A headline's wording is not evidence that the news is confirmed.
    surprise_report = bool(re.search(r"\b(hotter than expected|cooler than expected|above expectations|below expectations|above forecast|below forecast|surprise rate cut|unexpected rate hike|unexpected cut)\b", title, re.I))
    tentative = bool(UNCERTAIN.search(title)) and not surprise_report
    match = None
    for tag, pattern, direction, why in RULES:
        if re.search(pattern, combined, re.I):
            match = (tag, direction, why)
            break
    if not match:
        return Scenario("unclassified", "neutral", "Нет достаточного сигнала в тексте. Для CPI/NFP/FOMC важнее неожиданность относительно прогноза аналитиков.", tentative)
    tag, direction, why = match
    if tentative:
        return Scenario(tag, "neutral", "Заголовок описывает возможность, предупреждение или прогноз — факт события не подтвержден. " + why, True)
    return Scenario(tag, direction, why)


def wilson_interval(success: int, total: int, z: float = 1.96):
    """95% Wilson interval, descriptive only (not confidence in next prediction)."""
    if total < 1:
        return (0.0, 1.0)
    p = success / total
    denom = 1 + z * z / total
    center = (p + z*z/(2*total)) / denom
    radius = z*math.sqrt((p*(1-p)+z*z/(4*total))/total) / denom
    return max(0.0, center-radius), min(1.0, center+radius)


def evaluate(returns: List[float], minimum: int = 20, material_threshold: float = 0.10):
    """Return historical tendency only when enough observations and a Wilson lower bound > 0.5.

    Values are % returns, not price points. 0.1% filter avoids insignificant drift.
    A sample is not randomized and must never be labeled a win rate or forecast probability.
    """
    r = [x for x in returns if math.isfinite(x)]
    n = len(r)
    ups = sum(x > 0 for x in r)
    downs = sum(x < 0 for x in r)
    significant_up = sum(x >= material_threshold for x in r)
    significant_down = sum(x <= -material_threshold for x in r)
    if n == 0:
        return dict(n=0, status="none", direction="neutral")
    low_up, high_up = wilson_interval(significant_up, n)
    low_down, high_down = wilson_interval(significant_down, n)
    bias = "neutral"
    if n >= minimum:
        if low_up > 0.5 and significant_up > significant_down:
            bias = "up"
        elif low_down > 0.5 and significant_down > significant_up:
            bias = "down"
    return dict(
        n=n, status="measured" if n >= minimum else "insufficient",
        direction=bias,
        up=ups, down=downs,
        meaningful_up=significant_up, meaningful_down=significant_down,
        up_interval=(low_up, high_up), down_interval=(low_down, high_down),
        median=median(r), positive_share=ups / n,
        material_threshold=material_threshold,
    )


def russian_direction(direction: str):
    return {"up":"рост ↑", "down":"снижение ↓", "neutral":"неопределённо ↔"}.get(direction, "неопределённо ↔")

# Dates are examples from the supplied local research catalog, NOT quantitative
# input to the Bitcoin statistical estimator. Events with uncertain BTC outcomes
# are identified as qualitative, not inserted into the model as fabricated ticks.
HISTORICAL_EXAMPLES = {
    'tariff_relief': ['2025-04-09', '2025-05-12'],
    'tariff_escalation': ['2025-04-02', '2025-10-10'],
    'crypto_hack': ['2026-10-29'],
    'btc_policy_positive': ['2025-03-02', '2025-03-06'],
    'geopolitical_escalation': ['2025-06-13', '2026-02-28'],
    'fed_hawkish': ['2024-12-18'],
}
