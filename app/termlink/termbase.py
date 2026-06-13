import re
import json
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from pathlib import Path

from app.models import TermEntry, DomainEnum, MatchResult


class TermLink:
    def __init__(self):
        self._terms: Dict[str, TermEntry] = {}
        self._by_lang_pair: Dict[Tuple[str, str], List[str]] = {}

    def add_term(self, term: TermEntry) -> TermEntry:
        self._terms[term.id] = term
        lang_key = (term.source_lang, term.target_lang)
        if lang_key not in self._by_lang_pair:
            self._by_lang_pair[lang_key] = []
        self._by_lang_pair[lang_key].append(term.id)
        return term

    def get_term(self, term_id: str) -> Optional[TermEntry]:
        return self._terms.get(term_id)

    def find_terms_in_text(self, text: str, source_lang: str, target_lang: str,
                           domain: Optional[DomainEnum] = None) -> List[TermEntry]:
        lang_key = (source_lang, target_lang)
        term_ids = self._by_lang_pair.get(lang_key, [])
        found = []
        for tid in term_ids:
            term = self._terms.get(tid)
            if not term:
                continue
            if domain and term.domain and term.domain != domain:
                continue
            if re.search(re.escape(term.source_term), text, re.IGNORECASE):
                found.append(term)
        found.sort(key=lambda x: -len(x.source_term))
        return found

    def check_term_consistency(self, source_text: str, target_text: str,
                               source_lang: str, target_lang: str,
                               domain: Optional[DomainEnum] = None) -> Tuple[bool, List[Dict]]:
        terms = self.find_terms_in_text(source_text, source_lang, target_lang, domain)
        errors = []
        for term in terms:
            if not re.search(re.escape(term.target_term), target_text):
                errors.append({
                    "source_term": term.source_term,
                    "expected_target": term.target_term,
                    "actual_target": target_text
                })
        return (len(errors) == 0, errors)

    def apply_term_overrides(self, match_result: MatchResult,
                             source_lang: str, target_lang: str) -> MatchResult:
        terms = self.find_terms_in_text(
            match_result.source_text, source_lang, target_lang,
            DomainEnum(match_result.domain) if match_result.domain else None
        )
        if not terms:
            return match_result

        overrides = []
        modified_target = match_result.target_text
        for term in terms:
            pattern = re.compile(re.escape(term.source_term), re.IGNORECASE)
            if pattern.search(match_result.source_text):
                term.usage_count += 1
                modified_target = re.sub(
                    r'\b' + re.escape(term.target_term) + r'\b',
                    term.target_term,
                    modified_target
                )
                overrides.append({
                    "source": term.source_term,
                    "target": term.target_term
                })

        if overrides:
            match_result.target_text = modified_target
            match_result.term_overrides = overrides

        return match_result

    def increment_usage(self, term_id: str) -> None:
        term = self._terms.get(term_id)
        if term:
            term.usage_count += 1

    def get_top_terms(self, limit: int = 10) -> List[TermEntry]:
        terms = list(self._terms.values())
        terms.sort(key=lambda x: -x.usage_count)
        return terms[:limit]

    def get_all(self) -> List[TermEntry]:
        return list(self._terms.values())

    def to_dict(self) -> Dict:
        return {
            "terms": {k: v.model_dump(mode='json') for k, v in self._terms.items()}
        }

    def load_dict(self, data: Dict) -> None:
        self._terms.clear()
        self._by_lang_pair.clear()
        for term_data in data.get("terms", {}).values():
            term_data['created_at'] = datetime.fromisoformat(term_data['created_at'])
            if 'domain' in term_data and term_data['domain']:
                term_data['domain'] = DomainEnum(term_data['domain'])
            term = TermEntry(**term_data)
            self.add_term(term)

    def dump_json(self, filepath: str) -> None:
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    def load_json(self, filepath: str) -> None:
        if Path(filepath).exists():
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.load_dict(data)


term_link = TermLink()
