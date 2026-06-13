from typing import Optional, Tuple, Dict, Any

from app.models import (
    AdoptionRequest, AdoptionRecord, TranslationUnit,
    MatchRequest, MatchResult, DomainEnum
)
from app.tupaired import tu_storage
from app.fuzzy import fuzzy_matcher
from app.termlink import term_link
from app.stats import stats_collector


class TranslationWorkflow:
    def __init__(self):
        pass

    def match_and_apply_terms(self, request: MatchRequest,
                              top_k: int = 5) -> list[MatchResult]:
        results = fuzzy_matcher.match(request, top_k)
        for result in results:
            if result.match_type in ['exact', 'normalized', 'sequence', 'jaccard']:
                result = term_link.apply_term_overrides(
                    result, request.source_lang, request.target_lang
                )
        return results

    def process_adoption(self, request: AdoptionRequest,
                         apply_term_override: bool = True) -> Tuple[bool, Optional[TranslationUnit], str]:
        tu = tu_storage.get_tu(request.tu_id)
        if not tu:
            return False, None, "Translation unit not found"

        adoption_record = AdoptionRecord(
            tu_id=request.tu_id,
            translator_id=request.translator_id,
            project_id=request.project_id,
            action=request.action
        )
        stats_collector.record_adoption(adoption_record)
        stats_collector.record_project_sentence(request.project_id)
        stats_collector.record_translator_sentence(request.translator_id)

        if request.action == 'adopt':
            if apply_term_override:
                temp_result = MatchResult(
                    source_text=tu.source_text,
                    target_text=tu.target_text,
                    similarity=1.0,
                    domain=tu.domain,
                    project_id=tu.project_id,
                    tu_id=tu.id,
                    quality_score=tu.quality_score,
                    usage_count=tu.usage_count,
                    match_type='adopt'
                )
                temp_result = term_link.apply_term_overrides(
                    temp_result, tu.source_lang, tu.target_lang
                )
                if temp_result.term_overrides:
                    tu.target_text = temp_result.target_text

            incremented = tu_storage.increment_usage(
                request.tu_id, request.translator_id, request.project_id
            )
            return True, tu, "Adopted successfully" if incremented else "Already counted for this translator/project"

        elif request.action == 'modify':
            if not request.modified_target:
                return False, None, "Modified target is required for modify action"

            consistent, errors = term_link.check_term_consistency(
                tu.source_text, request.modified_target,
                tu.source_lang, tu.target_lang, tu.domain
            )
            if not consistent:
                return False, None, f"Term consistency check failed: {errors}"

            new_tu = tu_storage.create_version(
                tu, request.modified_target, request.translator_id,
                request.quality_score
            )

            adoption_record_new = AdoptionRecord(
                tu_id=new_tu.id,
                translator_id=request.translator_id,
                project_id=request.project_id,
                action='adopt'
            )
            stats_collector.record_adoption(adoption_record_new)
            tu_storage.increment_usage(
                new_tu.id, request.translator_id, request.project_id
            )

            return True, new_tu, "Modified version created and adopted"

        elif request.action == 'reject':
            return True, None, "Rejected successfully"

        else:
            return False, None, f"Unknown action: {request.action}"

    def manual_add_tu(self, source_text: str, target_text: str,
                      source_lang: str, target_lang: str,
                      project_id: str, translator_id: str,
                      domain: DomainEnum = DomainEnum.GENERAL,
                      quality_score: float = 0.5) -> Tuple[bool, Optional[TranslationUnit], str]:
        consistent, errors = term_link.check_term_consistency(
            source_text, target_text, source_lang, target_lang, domain
        )
        if not consistent:
            return False, None, f"Term consistency check failed: {errors}"

        tu = TranslationUnit(
            source_text=source_text,
            target_text=target_text,
            source_lang=source_lang,
            target_lang=target_lang,
            domain=domain,
            project_id=project_id,
            translator_id=translator_id,
            quality_score=quality_score
        )
        tu_storage.add_tu(tu)
        return True, tu, "Added successfully"

    def get_tu_versions(self, source_text: str, source_lang: str, target_lang: str) -> list[Dict[str, Any]]:
        versions = tu_storage.get_versions(source_text, source_lang, target_lang)
        return [
            {
                "id": v.id,
                "target_text": v.target_text,
                "translator_id": v.translator_id,
                "created_at": v.created_at,
                "quality_score": v.quality_score,
                "usage_count": v.usage_count,
                "version": v.version,
                "parent_id": v.parent_id
            }
            for v in versions
        ]


workflow = TranslationWorkflow()
