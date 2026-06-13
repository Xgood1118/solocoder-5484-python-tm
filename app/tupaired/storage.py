import re
import json
import unicodedata
from datetime import datetime
from typing import List, Dict, Optional, Tuple
from pathlib import Path

from app.models import TranslationUnit, DomainEnum


def normalize_text(text: str) -> str:
    text = unicodedata.normalize('NFKC', text)
    text = text.replace('　', ' ')
    text = re.sub(r'[^\w\s\u4e00-\u9fff]', ' ', text)
    text = re.sub(r'\s+', ' ', text)
    text = text.strip().lower()
    return text


class TUStorage:
    def __init__(self):
        self._tus: Dict[str, TranslationUnit] = {}
        self._by_source: Dict[str, List[str]] = {}
        self._by_normalized: Dict[str, List[str]] = {}
        self._by_project: Dict[str, List[str]] = {}
        self._by_domain: Dict[str, List[str]] = {}
        self._by_translator: Dict[str, List[str]] = {}
        self._usage_keys: set = set()

    def add_tu(self, tu: TranslationUnit) -> TranslationUnit:
        tu.normalized_source = normalize_text(tu.source_text)
        self._tus[tu.id] = tu

        source_key = (tu.source_text, tu.source_lang, tu.target_lang)
        if source_key not in self._by_source:
            self._by_source[source_key] = []
        self._by_source[source_key].append(tu.id)

        norm_key = (tu.normalized_source, tu.source_lang, tu.target_lang)
        if norm_key not in self._by_normalized:
            self._by_normalized[norm_key] = []
        self._by_normalized[norm_key].append(tu.id)

        if tu.project_id not in self._by_project:
            self._by_project[tu.project_id] = []
        self._by_project[tu.project_id].append(tu.id)

        if tu.domain not in self._by_domain:
            self._by_domain[tu.domain] = []
        self._by_domain[tu.domain].append(tu.id)

        if tu.translator_id not in self._by_translator:
            self._by_translator[tu.translator_id] = []
        self._by_translator[tu.translator_id].append(tu.id)

        return tu

    def get_tu(self, tu_id: str) -> Optional[TranslationUnit]:
        return self._tus.get(tu_id)

    def get_by_source(self, source_text: str, source_lang: str, target_lang: str) -> List[TranslationUnit]:
        key = (source_text, source_lang, target_lang)
        tu_ids = self._by_source.get(key, [])
        return self._sort_tus([self._tus[tid] for tid in tu_ids if tid in self._tus])

    def get_by_normalized(self, normalized: str, source_lang: str, target_lang: str) -> List[TranslationUnit]:
        key = (normalized, source_lang, target_lang)
        tu_ids = self._by_normalized.get(key, [])
        return self._sort_tus([self._tus[tid] for tid in tu_ids if tid in self._tus])

    def get_all(self) -> List[TranslationUnit]:
        return list(self._tus.values())

    def get_by_domain(self, domain: str) -> List[TranslationUnit]:
        tu_ids = self._by_domain.get(domain, [])
        return [self._tus[tid] for tid in tu_ids if tid in self._tus]

    def get_by_project(self, project_id: str) -> List[TranslationUnit]:
        tu_ids = self._by_project.get(project_id, [])
        return [self._tus[tid] for tid in tu_ids if tid in self._tus]

    def get_by_translator(self, translator_id: str) -> List[TranslationUnit]:
        tu_ids = self._by_translator.get(translator_id, [])
        return [self._tus[tid] for tid in tu_ids if tid in self._tus]

    def _sort_tus(self, tus: List[TranslationUnit]) -> List[TranslationUnit]:
        return sorted(tus, key=lambda x: (-x.quality_score, -x.usage_count))

    def increment_usage(self, tu_id: str, translator_id: str, project_id: str) -> bool:
        usage_key = f"{translator_id}:{project_id}:{tu_id}"
        if usage_key in self._usage_keys:
            return False
        tu = self._tus.get(tu_id)
        if tu:
            tu.usage_count += 1
            self._usage_keys.add(usage_key)
            return True
        return False

    def create_version(self, parent_tu: TranslationUnit, new_target: str,
                       translator_id: str, quality_score: Optional[float] = None) -> TranslationUnit:
        new_tu = TranslationUnit(
            source_text=parent_tu.source_text,
            target_text=new_target,
            source_lang=parent_tu.source_lang,
            target_lang=parent_tu.target_lang,
            domain=parent_tu.domain,
            project_id=parent_tu.project_id,
            translator_id=translator_id,
            quality_score=quality_score if quality_score is not None else parent_tu.quality_score,
            version=parent_tu.version + 1,
            parent_id=parent_tu.id
        )
        return self.add_tu(new_tu)

    def get_versions(self, source_text: str, source_lang: str, target_lang: str) -> List[TranslationUnit]:
        return self.get_by_source(source_text, source_lang, target_lang)

    def count_by_domain(self) -> Dict[str, int]:
        return {domain: len(ids) for domain, ids in self._by_domain.items()}

    def get_all_normalized(self) -> List[Tuple[str, TranslationUnit]]:
        results = []
        for tu in self._tus.values():
            results.append((tu.normalized_source, tu))
        return results

    def to_dict(self) -> Dict:
        return {
            "tus": {k: v.model_dump(mode='json') for k, v in self._tus.items()},
            "usage_keys": list(self._usage_keys)
        }

    def load_dict(self, data: Dict) -> None:
        self._tus.clear()
        self._by_source.clear()
        self._by_normalized.clear()
        self._by_project.clear()
        self._by_domain.clear()
        self._by_translator.clear()
        self._usage_keys = set(data.get("usage_keys", []))

        for tu_data in data.get("tus", {}).values():
            tu_data['created_at'] = datetime.fromisoformat(tu_data['created_at'])
            if 'domain' in tu_data and isinstance(tu_data['domain'], str):
                tu_data['domain'] = DomainEnum(tu_data['domain'])
            tu = TranslationUnit(**tu_data)
            self.add_tu(tu)

    def dump_json(self, filepath: str) -> None:
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    def load_json(self, filepath: str) -> None:
        if Path(filepath).exists():
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.load_dict(data)


tu_storage = TUStorage()
