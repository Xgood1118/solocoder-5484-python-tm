import re
import csv
import io
from typing import List, Dict, Any, Tuple, Optional
from xml.etree import ElementTree as ET

from sentence_splitter import SentenceSplitter

from app.models import (
    TranslationUnit, DomainEnum, ImportResult,
    AlignmentResult, TermEntry
)
from app.tupaired import tu_storage
from app.termlink import term_link


def split_sentences(text: str, lang: str) -> List[str]:
    lang_map = {
        'zh': 'zh',
        'en': 'en',
        'ja': 'ja',
        'fr': 'fr',
        'de': 'de',
        'es': 'es',
        'ru': 'ru',
        'ar': 'ar',
        'ko': 'ko'
    }
    splitter_lang = lang_map.get(lang, 'en')

    if lang == 'zh' or lang == 'ja' or lang == 'ko':
        sentences = re.split(r'(?<=[。！？!?])\s*', text)
    else:
        try:
            splitter = SentenceSplitter(language=splitter_lang)
            sentences = splitter.split(text)
        except Exception:
            sentences = re.split(r'(?<=[.!?])\s+', text)

    return [s.strip() for s in sentences if s.strip()]


def check_alignment_quality(src: str, tgt: str) -> bool:
    src_len = len(src)
    tgt_len = len(tgt)
    if src_len == 0 or tgt_len == 0:
        return False
    ratio = max(src_len, tgt_len) / min(src_len, tgt_len)
    if ratio > 5.0:
        return False
    special_chars = r'[®™©—–•]'
    src_special = len(re.findall(special_chars, src))
    tgt_special = len(re.findall(special_chars, tgt))
    if abs(src_special - tgt_special) > 2:
        return False
    return True


class ImportExport:
    def __init__(self):
        pass

    def align_paragraphs(self, source_paragraph: str, target_paragraph: str,
                         source_lang: str, target_lang: str,
                         project_id: str, translator_id: str,
                         domain: DomainEnum = DomainEnum.GENERAL) -> AlignmentResult:
        src_sentences = split_sentences(source_paragraph, source_lang)
        tgt_sentences = split_sentences(target_paragraph, target_lang)

        success = []
        failed = []

        max_len = max(len(src_sentences), len(tgt_sentences))
        for i in range(max_len):
            src = src_sentences[i] if i < len(src_sentences) else ""
            tgt = tgt_sentences[i] if i < len(tgt_sentences) else ""

            if not src or not tgt:
                failed.append({
                    "index": i,
                    "source": src,
                    "target": tgt,
                    "reason": "Missing sentence pair"
                })
                continue

            if not check_alignment_quality(src, tgt):
                failed.append({
                    "index": i,
                    "source": src,
                    "target": tgt,
                    "reason": "Length ratio or special character mismatch"
                })
                continue

            success.append({
                "index": i,
                "source": src,
                "target": tgt
            })

        return AlignmentResult(success=success, failed=failed)

    def import_aligned(self, alignment: AlignmentResult, source_lang: str, target_lang: str,
                       project_id: str, translator_id: str,
                       domain: DomainEnum = DomainEnum.GENERAL,
                       quality_score: float = 0.7) -> ImportResult:
        success_count = 0
        failed_items = []

        for item in alignment.success:
            consistent, errors = term_link.check_term_consistency(
                item['source'], item['target'], source_lang, target_lang, domain
            )
            if not consistent:
                failed_items.append({
                    "source": item['source'],
                    "target": item['target'],
                    "errors": errors
                })
                continue

            tu = TranslationUnit(
                source_text=item['source'],
                target_text=item['target'],
                source_lang=source_lang,
                target_lang=target_lang,
                domain=domain,
                project_id=project_id,
                translator_id=translator_id,
                quality_score=quality_score
            )
            tu_storage.add_tu(tu)
            success_count += 1

        return ImportResult(
            total=len(alignment.success) + len(alignment.failed),
            success=success_count,
            failed=len(alignment.failed) + len(failed_items),
            alignment=alignment,
            failed_items=failed_items
        )

    def import_csv(self, csv_content: str, source_lang: str, target_lang: str,
                   project_id: str, translator_id: str,
                   domain: DomainEnum = DomainEnum.GENERAL,
                   has_header: bool = True) -> ImportResult:
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)

        if has_header and rows:
            rows = rows[1:]

        success_count = 0
        failed_count = 0
        failed_items = []

        for row in rows:
            if len(row) < 2:
                failed_count += 1
                failed_items.append({"row": row, "error": "Insufficient columns"})
                continue

            source_text = row[0].strip()
            target_text = row[1].strip()

            if not source_text or not target_text:
                failed_count += 1
                failed_items.append({"row": row, "error": "Empty source or target"})
                continue

            consistent, errors = term_link.check_term_consistency(
                source_text, target_text, source_lang, target_lang, domain
            )
            if not consistent:
                failed_count += 1
                failed_items.append({
                    "source": source_text,
                    "target": target_text,
                    "errors": errors
                })
                continue

            tu = TranslationUnit(
                source_text=source_text,
                target_text=target_text,
                source_lang=source_lang,
                target_lang=target_lang,
                domain=domain,
                project_id=project_id,
                translator_id=translator_id
            )
            tu_storage.add_tu(tu)
            success_count += 1

        return ImportResult(
            total=len(rows),
            success=success_count,
            failed=failed_count,
            failed_items=failed_items
        )

    def import_tmx(self, tmx_content: str, project_id: str, translator_id: str,
                   domain: DomainEnum = DomainEnum.GENERAL) -> ImportResult:
        try:
            root = ET.fromstring(tmx_content)
        except ET.ParseError as e:
            return ImportResult(total=0, success=0, failed=1,
                                failed_items=[{"error": f"XML parse error: {str(e)}"}])

        body = root.find('.//body')
        if body is None:
            return ImportResult(total=0, success=0, failed=1,
                                failed_items=[{"error": "No <body> element found"}])

        tus = body.findall('.//tu')
        success_count = 0
        failed_count = 0
        failed_items = []

        for tu_elem in tus:
            tuvs = tu_elem.findall('.//tuv')
            if len(tuvs) < 2:
                failed_count += 1
                failed_items.append({"error": "Less than 2 <tuv> elements"})
                continue

            lang_map = {}
            for tuv in tuvs:
                lang = tuv.get('{http://www.w3.org/XML/1998/namespace}lang') or tuv.get('lang')
                seg = tuv.find('.//seg')
                if lang and seg is not None and seg.text:
                    lang_map[lang.lower()] = seg.text.strip()

            if len(lang_map) < 2:
                failed_count += 1
                failed_items.append({"error": "Insufficient language variants"})
                continue

            langs = sorted(lang_map.keys())
            source_lang = langs[0]
            target_lang = langs[1]
            source_text = lang_map[source_lang]
            target_text = lang_map[target_lang]

            consistent, errors = term_link.check_term_consistency(
                source_text, target_text, source_lang, target_lang, domain
            )
            if not consistent:
                failed_count += 1
                failed_items.append({
                    "source": source_text,
                    "target": target_text,
                    "errors": errors
                })
                continue

            tu = TranslationUnit(
                source_text=source_text,
                target_text=target_text,
                source_lang=source_lang,
                target_lang=target_lang,
                domain=domain,
                project_id=project_id,
                translator_id=translator_id
            )
            tu_storage.add_tu(tu)
            success_count += 1

        return ImportResult(
            total=len(tus),
            success=success_count,
            failed=failed_count,
            failed_items=failed_items
        )

    def export_tmx(self, source_lang: Optional[str] = None,
                   target_lang: Optional[str] = None,
                   domain: Optional[DomainEnum] = None) -> str:
        tus = tu_storage.get_all()
        if source_lang:
            tus = [t for t in tus if t.source_lang == source_lang]
        if target_lang:
            tus = [t for t in tus if t.target_lang == target_lang]
        if domain:
            tus = [t for t in tus if t.domain == domain]

        root = ET.Element('tmx', attrib={
            'version': '1.4',
            'xmlns': 'http://www.lisa.org/tmx/tmx14.dtd'
        })

        header = ET.SubElement(root, 'header', attrib={
            'creationtool': 'TM System',
            'creationtoolversion': '1.0',
            'datatype': 'PlainText',
            'segtype': 'sentence',
            'adminlang': 'en',
            'srclang': source_lang or 'en'
        })

        body = ET.SubElement(root, 'body')

        for tu in tus:
            tu_elem = ET.SubElement(body, 'tu')
            tu_elem.set('creationdate', tu.created_at.strftime('%Y%m%dT%H%M%SZ'))

            tuv_src = ET.SubElement(tu_elem, 'tuv')
            tuv_src.set('{http://www.w3.org/XML/1998/namespace}lang', tu.source_lang)
            seg_src = ET.SubElement(tuv_src, 'seg')
            seg_src.text = tu.source_text

            tuv_tgt = ET.SubElement(tu_elem, 'tuv')
            tuv_tgt.set('{http://www.w3.org/XML/1998/namespace}lang', tu.target_lang)
            seg_tgt = ET.SubElement(tuv_tgt, 'seg')
            seg_tgt.text = tu.target_text

        ET.indent(root, space='  ')
        return '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(root, encoding='unicode')

    def export_csv(self, source_lang: Optional[str] = None,
                   target_lang: Optional[str] = None,
                   domain: Optional[DomainEnum] = None) -> str:
        tus = tu_storage.get_all()
        if source_lang:
            tus = [t for t in tus if t.source_lang == source_lang]
        if target_lang:
            tus = [t for t in tus if t.target_lang == target_lang]
        if domain:
            tus = [t for t in tus if t.domain == domain]

        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['source', 'target', 'domain', 'project_id', 'quality_score'])

        for tu in tus:
            writer.writerow([
                tu.source_text,
                tu.target_text,
                tu.domain,
                tu.project_id,
                tu.quality_score
            ])

        return output.getvalue()

    def import_term_csv(self, csv_content: str, has_header: bool = True) -> ImportResult:
        reader = csv.reader(io.StringIO(csv_content))
        rows = list(reader)

        if has_header and rows:
            rows = rows[1:]

        success_count = 0
        failed_count = 0
        failed_items = []

        for row in rows:
            if len(row) < 4:
                failed_count += 1
                failed_items.append({"row": row, "error": "Insufficient columns"})
                continue

            source_term = row[0].strip()
            target_term = row[1].strip()
            source_lang = row[2].strip().lower()
            target_lang = row[3].strip().lower()
            domain_str = row[4].strip() if len(row) > 4 else None

            if not source_term or not target_term:
                failed_count += 1
                failed_items.append({"row": row, "error": "Empty term"})
                continue

            domain = DomainEnum(domain_str) if domain_str else None
            term = TermEntry(
                source_term=source_term,
                target_term=target_term,
                source_lang=source_lang,
                target_lang=target_lang,
                domain=domain
            )
            term_link.add_term(term)
            success_count += 1

        return ImportResult(
            total=len(rows),
            success=success_count,
            failed=failed_count,
            failed_items=failed_items
        )


import_export = ImportExport()
