"""Модуль «Подбор» целиком: расчёт → веб-поиск по каждому бренду → проверка → текст ответа."""
from __future__ import annotations

from dataclasses import dataclass, field

from .answer import render
from .calc import EquipmentRequest, calculate
from .search import SearchResult, WebSearcher


@dataclass
class PodborResult:
    parts: list[str]                     # текст для карточки (1–3 части)
    totals_rf: dict[str, float]          # бренд → итог РФ по подтверждённым ценам, ₽
    searches: list[SearchResult] = field(default_factory=list)
    version: int = 1

    @property
    def text(self) -> str:
        return "\n\n".join(self.parts)


def run_podbor(req: EquipmentRequest, searcher: WebSearcher | None, version: int = 1,
               cached: list[SearchResult] | None = None, prices: bool | None = None, llm=None) -> PodborResult:
    if req.wishes and llm is not None and not req.constraints:
        from .wishes import parse_wishes
        cons, warns = parse_wishes(req.wishes, llm)
        if warns:
            cons["parse_warnings"] = warns
        req.constraints = cons
    calc = calculate(req)
    searches: list[SearchResult] = []
    if calc.ok:
        if cached is not None:
            searches = cached
        elif searcher is not None:
            searches = [searcher.search(req, calc, b, prices=prices) for b in req.brands]
    parts, totals = render(req, calc, searches, version=version)
    return PodborResult(parts, totals, searches, version)
