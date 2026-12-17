"""Draft publication clearance documents from the same source as the proceedings."""

from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import yaml
from docx import Document
from docx.enum.section import WD_ORIENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Cm, Pt
from jinja2 import Environment, StrictUndefined

from .render import BuildError, build_display_model, load_render_config
from .storage import _humanize_issue, read_proceedings
from .validate import validate_submissions

APPENDIX = "Приложение № 1 — Перечень материалов.docx"
CONCLUSION = "Экспертное заключение.docx"
PROTOCOL = "Протокол ЭК.docx"


def _fill_template(path: Path, destination: Path, context: dict[str, object]) -> None:
    document = Document(path)
    environment = Environment(undefined=StrictUndefined, autoescape=False)
    for paragraph in document.paragraphs:
        if "{{" in paragraph.text:
            text = environment.from_string(paragraph.text).render(context)
            paragraph.runs[0].text = text
            for run in paragraph.runs[1:]:
                run.text = ""
    document.core_properties.title = destination.stem
    document.core_properties.subject = "Проект для рассмотрения экспертной комиссией"
    document.save(destination)


def build_publication_documents(
    config_path: Path,
    proceedings_path: Path = Path("data/proceedings.yaml"),
    output_dir: Path = Path("build/publication"),
) -> list[Path]:
    """Keep every included record, even those without an abstract; never infer authors."""
    submissions = read_proceedings(proceedings_path)
    if not submissions:
        raise BuildError("No submissions found in proceedings source")
    if len({s.code for s in submissions}) != len(submissions):
        raise BuildError("Duplicate submission codes in proceedings source")
    records = validate_submissions(submissions)
    if any(r.errors for r in records):
        raise BuildError("Fix structural errors before generating publication documents")
    project_root = config_path.resolve().parent.parent
    config = load_render_config(config_path, project_root)
    display = build_display_model(
        submissions,
        config.program_sections,
        config.pretalx_section_mapping,
        config.submission_section_mapping,
    )
    ordered = list(display.plenary.submissions) if display.plenary else []
    ordered.extend(s for group in display.sections for s in group.submissions)
    if len(ordered) != len(submissions):
        raise BuildError("Publication list does not cover every proceedings record")
    by_code = {s.code: s for s in submissions}
    metadata = yaml.safe_load(config_path.read_text(encoding="utf-8"))
    collection = metadata["publication"]["bibliographic_description"].rstrip(". ")
    output_dir.mkdir(parents=True, exist_ok=True)
    context = {"collection": collection, "count": len(ordered)}
    for stem, filename in (("conclusion", CONCLUSION), ("protocol", PROTOCOL)):
        _fill_template(
            project_root / "templates/publication" / f"{stem}.docx",
            output_dir / filename,
            context,
        )

    document = Document()
    document.core_properties.title = "Приложение № 1. Перечень материалов сборника"
    section = document.sections[0]
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = Cm(29.7), Cm(21)
    section.top_margin = section.bottom_margin = Cm(1.5)
    section.left_margin = Cm(2)
    section.right_margin = Cm(1.5)
    normal = document.styles["Normal"]
    normal.font.name = "Times New Roman"
    normal.font.size = Pt(11)
    normal.paragraph_format.space_after = Pt(3)
    normal.paragraph_format.line_spacing = 1
    paragraph = document.add_paragraph(
        "Приложение № 1\nк экспертному заключению от «___» __________ 20___ г. № ___\n"
        "и протоколу экспертной комиссии от «___» __________ 20___ г. № ___"
    )
    paragraph.alignment = WD_ALIGN_PARAGRAPH.RIGHT
    paragraph = document.add_paragraph("ПЕРЕЧЕНЬ МАТЕРИАЛОВ СБОРНИКА")
    paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
    paragraph.runs[0].bold = True
    document.add_paragraph(collection + ".")
    document.add_paragraph(
        f"Всего материалов: {len(ordered)}. Нумерация сквозная, порядок соответствует сборнику. "
        "Цифры при фамилиях обозначают аффилиации в пределах одной строки таблицы."
    )
    table = document.add_table(rows=1, cols=4)
    table.style = "Table Grid"
    table.autofit = False
    for index, width in enumerate((1.2, 6.4, 9.2, 9.4)):
        table.columns[index].width = Cm(width)
        table.rows[0].cells[index].width = Cm(width)
    for cell, text in zip(
        table.rows[0].cells,
        ("№", "Авторы", "Аффилиации авторов", "Название материала"),
        strict=True,
    ):
        cell.text = text
        cell.paragraphs[0].runs[0].bold = True
    repeat = OxmlElement("w:tblHeader")
    table.rows[0]._tr.get_or_add_trPr().append(repeat)
    manifest = []
    csv_rows = []
    for number, item in enumerate(ordered, 1):
        source = by_code[item.code]
        cells = table.add_row().cells
        cells[0].text = str(number)
        paragraph = cells[1].paragraphs[0]
        for index, author in enumerate(source.authors):
            if index:
                paragraph.add_run("; ")
            paragraph.add_run(author.name)
            if author.affiliations:
                run = paragraph.add_run(",".join(map(str, author.affiliations)))
                run.font.superscript = True
        cells[2].text = "\n".join(f"{key}. {value}" for key, value in source.affiliations.items())
        cells[3].text = source.title
        manifest.append(
            {
                "number": number,
                "code": source.code,
                "title": source.title,
                "authors": [
                    {"name": a.name, "affiliations": a.affiliations} for a in source.authors
                ],
                "affiliations": source.affiliations,
                "has_abstract": bool(source.abstract),
                "submission_type": source.submission_type.name,
            }
        )
        csv_authors = "; ".join(
            a.name + " [" + ",".join(map(str, a.affiliations)) + "]" for a in source.authors
        )
        csv_rows.append([number, source.code, csv_authors, cells[2].text, source.title])
    footer = section.footer.paragraphs[0]
    footer.alignment = WD_ALIGN_PARAGRAPH.CENTER
    footer.add_run("Приложение № 1 • Страница ")
    field = OxmlElement("w:fldSimple")
    field.set(qn("w:instr"), "PAGE")
    footer._p.append(field)
    document.save(output_dir / APPENDIX)

    with (output_dir / "Перечень материалов.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as stream:
        writer = csv.writer(stream, delimiter=";")
        writer.writerow(
            ["№", "Код заявки", "Авторы (индексы аффилиаций)", "Аффилиации", "Название"]
        )
        writer.writerows(csv_rows)
    (output_dir / "manifest.json").write_text(
        json.dumps(
            {
                "source": proceedings_path.as_posix(),
                "source_sha256": hashlib.sha256(proceedings_path.read_bytes()).hexdigest(),
                "total": len(ordered),
                "materials": manifest,
            },
            ensure_ascii=False,
            indent=2,
        )
        + "\n",
        encoding="utf-8",
    )
    notes = [
        "Документы подготовлены как проекты по предоставленным образцам.",
        f"В приложении {len(ordered)} позиций — все материалы текущего сборника, "
        "в том числе мастер-классы и записи без текста тезисов.",
        "Перед подписанием заполнить даты, номера заключения и протокола, период экспертизы "
        "и реквизиты приказа о комиссии; проверить состав и должности комиссии по образцам.",
        "Утверждения о результатах экспертизы взяты из образцов и подлежат подтверждению "
        "экспертной комиссией. Подписи не проставлены.",
        "Приложение № 1 является общим для заключения и протокола; "
        "в трёх документах должны совпадать реквизиты.",
        "После изменения состава сборника повторно сформировать весь комплект.",
        "",
        "Замечания к исходным данным (значения в приложении сохранены):",
    ]
    for record in records:
        if record.warnings:
            number = next(x["number"] for x in manifest if x["code"] == record.submission_code)
            notes.append(
                f"№ {number} [{record.submission_code}] {record.title}: "
                + "; ".join(_humanize_issue(w) for w in record.warnings)
            )
    (output_dir / "Памятка перед подписанием.txt").write_text(
        "\n".join(notes) + "\n", encoding="utf-8-sig"
    )
    return [output_dir / name for name in (CONCLUSION, PROTOCOL, APPENDIX)]
