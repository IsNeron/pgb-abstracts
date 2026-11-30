from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from docx import Document
from test_pipeline import CONFIG, normalize, raw

from esoil_proceedings.models import Author, SubmissionType
from esoil_proceedings.publication import APPENDIX, build_publication_documents
from esoil_proceedings.render import BuildError
from esoil_proceedings.storage import write_proceedings


class PublicationDocumentsTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.directory = Path(self.temp.name)
        self.source = self.directory / "proceedings.yaml"
        self.output = self.directory / "publication"
        regular = normalize(raw(code="REGULAR", title="Обычный доклад"))
        regular.authors = [Author("Иванов И.И.", [1, 2], "speaker", "private@example.com")]
        regular.affiliations = {1: "МГУ им. М.В. Ломоносова", 2: "Институт географии РАН"}
        plenary = normalize(raw(code="PLENARY", title="Пленарный доклад"))
        plenary.submission_type = SubmissionType(3, "Пленарный доклад")
        plenary.abstract = None
        master = normalize(raw(code="MASTER", title="Мастер-класс"))
        master.submission_type = SubmissionType(4, "Мастер-класс")
        self.values = [regular, plenary, master]

    def build(self):
        write_proceedings(self.source, "pgb2026", ("confirmed",), (), self.values)
        return build_publication_documents(CONFIG, self.source, self.output)

    def test_complete_ordered_appendix_and_linked_templates(self):
        paths = self.build()
        manifest = json.loads((self.output / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["total"], 3)
        self.assertEqual(
            [r["code"] for r in manifest["materials"]], ["PLENARY", "REGULAR", "MASTER"]
        )
        table = Document(self.output / APPENDIX).tables[0]
        self.assertEqual(len(table.rows), 4)
        row = table.rows[2]
        self.assertEqual(row.cells[3].text, "Обычный доклад")
        self.assertEqual(row.cells[2].text, "1. МГУ им. М.В. Ломоносова\n2. Институт географии РАН")
        self.assertTrue(
            any(r.font.superscript and r.text == "1,2" for r in row.cells[1].paragraphs[0].runs)
        )
        for path in paths[:2]:
            text = "\n".join(p.text for p in Document(path).paragraphs)
            self.assertIn("приложении № 1", text)
            self.assertIn("3", text)
            self.assertNotIn("Forests", text)
            self.assertNotIn("{{", text)
            self.assertNotIn("Заварзиной", text)
        appendix_xml = Document(paths[2])._element.xml
        self.assertNotIn("private@example.com", appendix_xml)
        notes = (self.output / "Памятка перед подписанием.txt").read_text(encoding="utf-8-sig")
        self.assertIn("PLENARY", notes)
        self.assertIn("отсутствует текст тезисов", notes)

    def test_structural_errors_do_not_produce_clearance(self):
        self.values[0].authors[0].affiliations = [99]
        with self.assertRaisesRegex(BuildError, "structural errors"):
            self.build()
        self.assertFalse(self.output.exists())

    def test_duplicate_codes_and_empty_collection_are_rejected(self):
        self.values.append(self.values[0])
        with self.assertRaisesRegex(BuildError, "Duplicate"):
            self.build()
        self.values = []
        with self.assertRaisesRegex(BuildError, "No submissions"):
            self.build()


if __name__ == "__main__":
    unittest.main()
