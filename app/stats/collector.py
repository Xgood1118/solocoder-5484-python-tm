import json
from datetime import datetime, timedelta
from typing import List, Dict, Optional, Tuple
from pathlib import Path
from collections import defaultdict, Counter

from app.config import settings
from app.models import AdoptionRecord, TranslatorStats, ProjectStats, StatsResponse
from app.tupaired import tu_storage


class StatsCollector:
    def __init__(self):
        self._adoptions: Dict[str, AdoptionRecord] = {}
        self._project_sentence_counts: Dict[str, int] = defaultdict(int)
        self._translator_sentence_counts: Dict[str, int] = defaultdict(int)

    def record_adoption(self, record: AdoptionRecord) -> None:
        self._adoptions[record.id] = record

    def record_project_sentence(self, project_id: str, count: int = 1) -> None:
        self._project_sentence_counts[project_id] += count

    def record_translator_sentence(self, translator_id: str, count: int = 1) -> None:
        self._translator_sentence_counts[translator_id] += count

    def get_translator_weekly_stats(self, translator_id: str,
                                    end_date: Optional[datetime] = None) -> TranslatorStats:
        if end_date is None:
            end_date = datetime.now()
        start_date = end_date - timedelta(days=7)

        adoptions = [
            r for r in self._adoptions.values()
            if r.translator_id == translator_id
            and r.action in ('adopt', 'modify')
            and start_date <= r.timestamp <= end_date
        ]

        hit_count = len(adoptions)
        total_count = self._translator_sentence_counts.get(translator_id, 0)
        adoption_rate = hit_count / total_count if total_count > 0 else 0.0
        time_saved = hit_count * settings.avg_translation_seconds

        return TranslatorStats(
            translator_id=translator_id,
            week_start=start_date.strftime('%Y-%m-%d'),
            week_end=end_date.strftime('%Y-%m-%d'),
            adoption_rate=adoption_rate,
            time_saved_seconds=time_saved,
            hit_count=hit_count,
            total_count=total_count
        )

    def get_project_stats(self, project_id: str) -> ProjectStats:
        tus = tu_storage.get_by_project(project_id)
        tu_count = len(tus)
        total_sentences = self._project_sentence_counts.get(project_id, 0)
        reuse_rate = tu_count / total_sentences if total_sentences > 0 else 0.0

        return ProjectStats(
            project_id=project_id,
            reuse_rate=reuse_rate,
            tu_count=tu_count,
            total_sentences=total_sentences
        )

    def get_top_translators_by_adoption_rate(self, limit: int = 10) -> List[Dict]:
        end_date = datetime.now()
        start_date = end_date - timedelta(days=7)

        translator_hits = defaultdict(int)
        for r in self._adoptions.values():
            if r.action in ('adopt', 'modify') and start_date <= r.timestamp <= end_date:
                translator_hits[r.translator_id] += 1

        results = []
        for translator_id, hits in translator_hits.items():
            total = self._translator_sentence_counts.get(translator_id, 0)
            rate = hits / total if total > 0 else 0.0
            results.append({
                "translator_id": translator_id,
                "adoption_rate": rate,
                "hit_count": hits,
                "total_count": total,
                "time_saved_seconds": hits * settings.avg_translation_seconds
            })

        results.sort(key=lambda x: -x["adoption_rate"])
        return results[:limit]

    def get_project_reuse_ranking(self) -> List[Dict]:
        project_ids = set(self._project_sentence_counts.keys())
        for tu in tu_storage.get_all():
            project_ids.add(tu.project_id)

        results = []
        for project_id in project_ids:
            stats = self.get_project_stats(project_id)
            results.append({
                "project_id": project_id,
                "reuse_rate": stats.reuse_rate,
                "tu_count": stats.tu_count,
                "total_sentences": stats.total_sentences
            })

        results.sort(key=lambda x: -x["reuse_rate"])
        return results

    def get_overall_stats(self) -> StatsResponse:
        tus = tu_storage.get_all()
        by_domain = tu_storage.count_by_domain()
        top_translators = self.get_top_translators_by_adoption_rate(10)
        project_ranking = self.get_project_reuse_ranking()

        return StatsResponse(
            total_tus=len(tus),
            by_domain=by_domain,
            top_translators=top_translators,
            project_reuse_rates=project_ranking
        )

    def get_top_terms(self, limit: int = 10) -> List[Dict]:
        from app.termlink import term_link
        terms = term_link.get_top_terms(limit)
        return [
            {
                "id": t.id,
                "source_term": t.source_term,
                "target_term": t.target_term,
                "source_lang": t.source_lang,
                "target_lang": t.target_lang,
                "domain": t.domain,
                "usage_count": t.usage_count
            }
            for t in terms
        ]

    def to_dict(self) -> Dict:
        return {
            "adoptions": {k: v.model_dump(mode='json') for k, v in self._adoptions.items()},
            "project_sentence_counts": dict(self._project_sentence_counts),
            "translator_sentence_counts": dict(self._translator_sentence_counts)
        }

    def load_dict(self, data: Dict) -> None:
        self._adoptions.clear()
        self._project_sentence_counts.clear()
        self._translator_sentence_counts.clear()

        for ad_data in data.get("adoptions", {}).values():
            ad_data['timestamp'] = datetime.fromisoformat(ad_data['timestamp'])
            record = AdoptionRecord(**ad_data)
            self._adoptions[record.id] = record

        self._project_sentence_counts = defaultdict(
            int, data.get("project_sentence_counts", {})
        )
        self._translator_sentence_counts = defaultdict(
            int, data.get("translator_sentence_counts", {})
        )

    def dump_json(self, filepath: str) -> None:
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)

    def load_json(self, filepath: str) -> None:
        if Path(filepath).exists():
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
                self.load_dict(data)


stats_collector = StatsCollector()
