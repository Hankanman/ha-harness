"""Arithmetic on stretches of time: ``(start, end)`` pairs, half open."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from datetime import datetime

Span = tuple[datetime, datetime]


def merge(spans: Iterable[Span]) -> list[Span]:
    """Spans sorted, with overlapping and touching ones joined."""
    merged: list[Span] = []
    for a, b in sorted(spans):
        if b <= a:
            continue
        if merged and a <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def subtract(spans: Sequence[Span], holes: Sequence[Span]) -> list[Span]:
    """What of ``spans`` the ``holes`` leave, merged."""
    result: list[Span] = []
    for a, b in spans:
        pieces = [(a, b)]
        for h_a, h_b in holes:
            next_pieces = []
            for p_a, p_b in pieces:
                if h_b <= p_a or h_a >= p_b:
                    next_pieces.append((p_a, p_b))
                    continue
                if h_a > p_a:
                    next_pieces.append((p_a, h_a))
                if h_b < p_b:
                    next_pieces.append((h_b, p_b))
            pieces = next_pieces
        result += pieces
    return merge(result)


def intersect(first: Sequence[Span], second: Sequence[Span]) -> list[Span]:
    """The time two sorted, merged span lists share."""
    result: list[Span] = []
    i = j = 0
    while i < len(first) and j < len(second):
        a = max(first[i][0], second[j][0])
        b = min(first[i][1], second[j][1])
        if b > a:
            result.append((a, b))
        if first[i][1] <= second[j][1]:
            i += 1
        else:
            j += 1
    return result


def complement(spans: Sequence[Span], start: datetime, end: datetime) -> list[Span]:
    """The parts of ``[start, end)`` outside ascending, merged ``spans``."""
    gaps: list[Span] = []
    moment = start
    for a, b in spans:
        if a > moment:
            gaps.append((moment, min(a, end)))
        moment = max(moment, b)
    if moment < end:
        gaps.append((moment, end))
    return [(a, b) for a, b in gaps if b > a]
