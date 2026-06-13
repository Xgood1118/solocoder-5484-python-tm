import re
from difflib import SequenceMatcher
from typing import List, Optional, Dict, Set, Tuple
from collections import Counter

import jieba

from app.config import settings
from app.models import TranslationUnit, MatchResult, MatchRequest
from app.tupaired import tu_storage
from app.tupaired.storage import normalize_text


def jaccard_similarity(set1: Set[str], set2: Set[str]) -> float:
    if not set1 or not set2:
        return 0.0
    intersection = len(set1 & set2)
    union = len(set1 | set2)
    return intersection / union if union > 0 else 0.0


def tokenize(text: str, lang: str) -> Set[str]:
    if lang == 'zh':
        tokens = jieba.lcut(text)
    else:
        tokens = re.findall(r'\b\w+\b', text.lower())
    return set(tokens)


class FuzzyMatcher:
    def __init__(self):
        pass

    def match(self, request: MatchRequest, top_k: int = 5) -> List[MatchResult]:
        source_text = request.source_text
        source_lang = request.source_lang
        target_lang = request.target_lang
        context_hits = request.context_hits or []
        domain_hint = request.domain

        exact_matches = tu_storage.get_by_source(source_text, source_lang, target_lang)
        if exact_matches:
            tu = exact_matches[0]
            return [MatchResult(
                source_text=tu.source_text,
                target_text=tu.target_text,
                similarity=1.0,
                domain=tu.domain,
                project_id=tu.project_id,
                tu_id=tu.id,
                quality_score=tu.quality_score,
                usage_count=tu.usage_count,
                match_type="exact"
            )]

        normalized = normalize_text(source_text)
        norm_matches = tu_storage.get_by_normalized(normalized, source_lang, target_lang)
        if norm_matches:
            tu = norm_matches[0]
            return [MatchResult(
                source_text=tu.source_text,
                target_text=tu.target_text,
                similarity=0.95,
                domain=tu.domain,
                project_id=tu.project_id,
                tu_id=tu.id,
                quality_score=tu.quality_score,
                usage_count=tu.usage_count,
                match_type="normalized"
            )]

        candidates: List[Tuple[TranslationUnit, float, str]] = []
        all_tus = tu_storage.get_all()

        for tu in all_tus:
            if tu.source_lang != source_lang or tu.target_lang != target_lang:
                continue

            seq_sim = SequenceMatcher(None, source_text, tu.source_text).ratio()
            if seq_sim >= settings.sequence_matcher_threshold:
                candidates.append((tu, seq_sim, "sequence"))
                continue

            src_tokens = tokenize(source_text, source_lang)
            tu_tokens = tokenize(tu.source_text, source_lang)
            jaccard_sim = jaccard_similarity(src_tokens, tu_tokens)
            if jaccard_sim >= settings.jaccard_threshold:
                candidates.append((tu, jaccard_sim, "jaccard"))

        if context_hits and candidates:
            context_domains = self._infer_context_domains(context_hits)
            domain_hint = self._select_domain_hint(context_domains, domain_hint)
            candidates = self._reorder_by_context(candidates, domain_hint)

        candidates.sort(key=lambda x: (-x[1], -x[0].quality_score, -x[0].usage_count))
        top_candidates = candidates[:top_k]

        results = []
        for tu, sim, match_type in top_candidates:
            results.append(MatchResult(
                source_text=tu.source_text,
                target_text=tu.target_text,
                similarity=sim,
                domain=tu.domain,
                project_id=tu.project_id,
                tu_id=tu.id,
                quality_score=tu.quality_score,
                usage_count=tu.usage_count,
                match_type=match_type
            ))

        return results

    def _infer_context_domains(self, context_hits: List[str]) -> Counter:
        domain_counts = Counter()
        for tu_id in context_hits:
            tu = tu_storage.get_tu(tu_id)
            if tu:
                domain_counts[tu.domain] += 1
        return domain_counts

    def _select_domain_hint(self, context_domains: Counter, explicit_hint: Optional[str]) -> Optional[str]:
        if explicit_hint:
            return explicit_hint
        if context_domains:
            return context_domains.most_common(1)[0][0]
        return None

    def _reorder_by_context(self, candidates: List[Tuple[TranslationUnit, float, str]],
                            domain_hint: Optional[str]) -> List[Tuple[TranslationUnit, float, str]]:
        if not domain_hint:
            return candidates

        def boost_score(item: Tuple[TranslationUnit, float, str]) -> Tuple[float, float, int, int]:
            tu, sim, _ = item
            domain_boost = 0.1 if tu.domain == domain_hint else 0.0
            return (-(sim + domain_boost), -tu.quality_score, -tu.usage_count)

        return sorted(candidates, key=boost_score)


fuzzy_matcher = FuzzyMatcher()
