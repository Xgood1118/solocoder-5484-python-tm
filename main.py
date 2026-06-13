import os
from datetime import datetime
from contextlib import asynccontextmanager
from typing import Optional

from fastapi import FastAPI, HTTPException, UploadFile, File, Query, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse, JSONResponse
from apscheduler.schedulers.background import BackgroundScheduler

from app.config import settings
from app.models import (
    TranslationUnit, MatchRequest, MatchResult,
    AdoptionRequest, TermEntry, DomainEnum,
    ImportResult, AlignmentResult
)
from app.tupaired import tu_storage
from app.fuzzy import fuzzy_matcher
from app.termlink import term_link
from app.import_export import import_export
from app.stats import stats_collector
from app.workflow import workflow


BACKUP_TU_FILE = os.path.join(settings.backup_dir, "tus_backup.json")
BACKUP_TERM_FILE = os.path.join(settings.backup_dir, "terms_backup.json")
BACKUP_STATS_FILE = os.path.join(settings.backup_dir, "stats_backup.json")


def load_backups():
    tu_storage.load_json(BACKUP_TU_FILE)
    term_link.load_json(BACKUP_TERM_FILE)
    stats_collector.load_json(BACKUP_STATS_FILE)


def dump_backups():
    tu_storage.dump_json(BACKUP_TU_FILE)
    term_link.dump_json(BACKUP_TERM_FILE)
    stats_collector.dump_json(BACKUP_STATS_FILE)
    print(f"[{datetime.now()}] Backup completed successfully")


@asynccontextmanager
async def lifespan(app: FastAPI):
    load_backups()
    scheduler = BackgroundScheduler()
    scheduler.add_job(
        dump_backups,
        'interval',
        minutes=settings.backup_interval_minutes
    )
    scheduler.start()
    yield
    scheduler.shutdown()
    dump_backups()


app = FastAPI(
    title="Translation Memory API",
    description="翻译记忆库后端系统 - 沉淀历史翻译、支持模糊匹配、术语联动、导入导出",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/")
async def root():
    return {
        "message": "Translation Memory API",
        "version": "1.0.0",
        "total_tus": len(tu_storage.get_all()),
        "total_terms": len(term_link.get_all())
    }


@app.get("/health")
async def health_check():
    return {"status": "healthy", "timestamp": datetime.now().isoformat()}


@app.post("/api/v1/match", response_model=list[MatchResult])
async def match_translation(request: MatchRequest, top_k: int = Query(5, ge=1, le=20)):
    results = workflow.match_and_apply_terms(request, top_k)
    return results


@app.post("/api/v1/adopt")
async def adopt_translation(request: AdoptionRequest):
    success, tu, message = workflow.process_adoption(request)
    if not success:
        raise HTTPException(status_code=400, detail=message)
    return {
        "success": True,
        "message": message,
        "tu": tu.model_dump(mode='json') if tu else None
    }


@app.post("/api/v1/tus", response_model=TranslationUnit)
async def create_tu(tu: TranslationUnit):
    consistent, errors = term_link.check_term_consistency(
        tu.source_text, tu.target_text,
        tu.source_lang, tu.target_lang, tu.domain
    )
    if not consistent:
        raise HTTPException(
            status_code=400,
            detail=f"Term consistency check failed: {errors}"
        )
    saved_tu = tu_storage.add_tu(tu)
    return saved_tu


@app.get("/api/v1/tus/versions")
async def get_tu_versions(source_text: str, source_lang: str, target_lang: str):
    versions = workflow.get_tu_versions(source_text, source_lang, target_lang)
    return {"count": len(versions), "versions": versions}


@app.get("/api/v1/tus/{tu_id}", response_model=TranslationUnit)
async def get_tu(tu_id: str):
    tu = tu_storage.get_tu(tu_id)
    if not tu:
        raise HTTPException(status_code=404, detail="Translation unit not found")
    return tu


@app.get("/api/v1/tus")
async def list_tus(
    domain: Optional[DomainEnum] = None,
    project_id: Optional[str] = None,
    translator_id: Optional[str] = None,
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None
):
    tus = tu_storage.get_all()
    if domain:
        tus = [t for t in tus if t.domain == domain]
    if project_id:
        tus = [t for t in tus if t.project_id == project_id]
    if translator_id:
        tus = [t for t in tus if t.translator_id == translator_id]
    if source_lang:
        tus = [t for t in tus if t.source_lang == source_lang]
    if target_lang:
        tus = [t for t in tus if t.target_lang == target_lang]
    return {"count": len(tus), "tus": tus}


@app.post("/api/v1/align", response_model=AlignmentResult)
async def align_paragraphs(
    source_paragraph: str,
    target_paragraph: str,
    source_lang: str,
    target_lang: str,
    project_id: str,
    translator_id: str,
    domain: DomainEnum = DomainEnum.GENERAL
):
    return import_export.align_paragraphs(
        source_paragraph, target_paragraph,
        source_lang, target_lang,
        project_id, translator_id, domain
    )


@app.post("/api/v1/import/aligned", response_model=ImportResult)
async def import_aligned(
    alignment: AlignmentResult,
    source_lang: str,
    target_lang: str,
    project_id: str,
    translator_id: str,
    domain: DomainEnum = DomainEnum.GENERAL,
    quality_score: float = Query(0.7, ge=0, le=1)
):
    return import_export.import_aligned(
        alignment, source_lang, target_lang,
        project_id, translator_id, domain, quality_score
    )


@app.post("/api/v1/import/csv", response_model=ImportResult)
async def import_csv(
    file: UploadFile = File(...),
    source_lang: str = Form("en"),
    target_lang: str = Form("zh"),
    project_id: str = Form("default"),
    translator_id: str = Form("system"),
    domain: DomainEnum = Form(DomainEnum.GENERAL),
    has_header: bool = Form(True)
):
    content = await file.read()
    csv_content = content.decode('utf-8-sig')
    return import_export.import_csv(
        csv_content, source_lang, target_lang,
        project_id, translator_id, domain, has_header
    )


@app.post("/api/v1/import/tmx", response_model=ImportResult)
async def import_tmx(
    file: UploadFile = File(...),
    project_id: str = Form("default"),
    translator_id: str = Form("system"),
    domain: DomainEnum = Form(DomainEnum.GENERAL)
):
    content = await file.read()
    tmx_content = content.decode('utf-8')
    return import_export.import_tmx(
        tmx_content, project_id, translator_id, domain
    )


@app.get("/api/v1/export/tmx", response_class=PlainTextResponse)
async def export_tmx(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    domain: Optional[DomainEnum] = None
):
    tmx_content = import_export.export_tmx(source_lang, target_lang, domain)
    return PlainTextResponse(
        content=tmx_content,
        media_type="application/xml",
        headers={"Content-Disposition": f"attachment; filename=tm_export_{datetime.now().strftime('%Y%m%d')}.tmx"}
    )


@app.get("/api/v1/export/csv", response_class=PlainTextResponse)
async def export_csv(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    domain: Optional[DomainEnum] = None
):
    csv_content = import_export.export_csv(source_lang, target_lang, domain)
    return PlainTextResponse(
        content=csv_content,
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename=tm_export_{datetime.now().strftime('%Y%m%d')}.csv"}
    )


@app.post("/api/v1/terms", response_model=TermEntry)
async def create_term(term: TermEntry):
    return term_link.add_term(term)


@app.get("/api/v1/terms/{term_id}", response_model=TermEntry)
async def get_term(term_id: str):
    term = term_link.get_term(term_id)
    if not term:
        raise HTTPException(status_code=404, detail="Term not found")
    return term


@app.get("/api/v1/terms")
async def list_terms(
    source_lang: Optional[str] = None,
    target_lang: Optional[str] = None,
    domain: Optional[DomainEnum] = None
):
    terms = term_link.get_all()
    if source_lang:
        terms = [t for t in terms if t.source_lang == source_lang]
    if target_lang:
        terms = [t for t in terms if t.target_lang == target_lang]
    if domain:
        terms = [t for t in terms if t.domain == domain]
    return {"count": len(terms), "terms": terms}


@app.get("/api/v1/terms/top")
async def get_top_terms(limit: int = Query(10, ge=1, le=50)):
    return {"terms": stats_collector.get_top_terms(limit)}


@app.post("/api/v1/import/terms/csv", response_model=ImportResult)
async def import_terms_csv(
    file: UploadFile = File(...),
    has_header: bool = Form(True)
):
    content = await file.read()
    csv_content = content.decode('utf-8-sig')
    return import_export.import_term_csv(csv_content, has_header)


@app.get("/api/v1/stats/overview")
async def get_overall_stats():
    return stats_collector.get_overall_stats()


@app.get("/api/v1/stats/translator/{translator_id}")
async def get_translator_stats(translator_id: str):
    return stats_collector.get_translator_weekly_stats(translator_id)


@app.get("/api/v1/stats/translators/top")
async def get_top_translators(limit: int = Query(10, ge=1, le=50)):
    return {"translators": stats_collector.get_top_translators_by_adoption_rate(limit)}


@app.get("/api/v1/stats/project/{project_id}")
async def get_project_stats(project_id: str):
    return stats_collector.get_project_stats(project_id)


@app.get("/api/v1/stats/projects/ranking")
async def get_project_ranking():
    return {"projects": stats_collector.get_project_reuse_ranking()}


@app.post("/api/v1/backup/save")
async def trigger_backup():
    dump_backups()
    return {"success": True, "message": "Backup completed", "timestamp": datetime.now().isoformat()}


@app.post("/api/v1/backup/load")
async def trigger_load():
    load_backups()
    return {
        "success": True,
        "message": "Backup loaded",
        "total_tus": len(tu_storage.get_all()),
        "total_terms": len(term_link.get_all())
    }


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "main:app",
        host="0.0.0.0",
        port=settings.port,
        reload=True
    )
