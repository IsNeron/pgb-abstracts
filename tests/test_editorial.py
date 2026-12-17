from __future__ import annotations

import copy
import tempfile
import unittest
from pathlib import Path

from esoil_proceedings.editorial import apply_editorial
from esoil_proceedings.normalize import normalize_submission
from esoil_proceedings.render import latex_richtext
from esoil_proceedings.richtext import richtext_plain


class EditorialTests(unittest.TestCase):
    def test_inline_bullets_become_hanging_list_without_changing_text(self):
        value = normalize_submission(
            {
                "code": "TEST",
                "state": "confirmed",
                "title": "Title",
                "abstract": "Преамбула: • Первый пункт; • Второй <em>пункт</em>.",
            }
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "rules.yaml"
            path.write_text(
                "submissions:\n  TEST:\n    split_bullet_list: true\n", encoding="utf-8"
            )
            apply_editorial([value], path)
            self.assertEqual(len(value.abstract["blocks"]), 3)
            text = richtext_plain(value.abstract)
            self.assertEqual(" ".join(text.split()), "Преамбула: • Первый пункт; • Второй пункт.")
            first = copy.deepcopy(value.to_dict())
            apply_editorial([value], path)
            self.assertEqual(first, value.to_dict())
            tex = latex_richtext(value.abstract)
            self.assertEqual(tex.count(r"\begin{itemize}"), 1)
            self.assertEqual(tex.count(r"\item "), 2)
            self.assertIn(r"Второй \textit{пункт}", tex)

    def test_explicit_bibliography_boundary_without_heading(self):
        value = normalize_submission(
            {
                "code": "TEST",
                "state": "confirmed",
                "title": "Title",
                "abstract": "Body. Funding support. Smith A. Reference.",
            }
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "rules.yaml"
            path.write_text(
                "submissions:\n  TEST:\n    funding_markers: ['Funding']\n"
                "    funding_end_markers: {Funding: 'Smith A.'}\n",
                encoding="utf-8",
            )
            apply_editorial([value], path)
            self.assertEqual(
                richtext_plain(value.abstract), "Body.\n\nSmith A. Reference.\n\nFunding support."
            )
            first = copy.deepcopy(value.to_dict())
            apply_editorial([value], path)
            self.assertEqual(first, value.to_dict())

    def test_move_funding_after_references_preserves_inline_and_provenance(self):
        value = normalize_submission(
            {
                "code": "TEST",
                "state": "confirmed",
                "title": "Title",
                "speakers": [{"name": "Иванов И.И.", "biography": "Institution"}],
                "abstract": "Body <sup>2</sup>. Funding grant 123. Литература 1. Reference.",
            }
        )
        source = copy.deepcopy(value.source)
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "rules.yaml"
            path.write_text(
                "submissions:\n  TEST:\n    funding_markers: ['Funding grant']\n",
                encoding="utf-8",
            )
            apply_editorial([value], path)
            self.assertEqual(
                richtext_plain(value.abstract),
                "Body 2.\n\nЛитература 1. Reference.\n\nFunding grant 123.",
            )
            self.assertEqual(value.abstract["blocks"][0]["children"][1]["type"], "superscript")
            self.assertEqual(value.abstract["blocks"][-1]["children"][0]["type"], "italic")
            first = copy.deepcopy(value.to_dict())
            apply_editorial([value], path)
            self.assertEqual(first, value.to_dict())
            self.assertEqual(source, value.source)

    def test_exact_affiliation_merge_retains_author_links(self):
        value = normalize_submission(
            {
                "code": "TEST",
                "state": "confirmed",
                "title": "Title",
                "speakers": [{"name": "Иванов И.И.", "biography": "Long name + Other"}],
                "answers": [
                    {"question": {"identifier": "CDHXWQFZ"}, "answer": "Петров П.П., Alias"}
                ],
            }
        )
        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "rules.yaml"
            path.write_text("affiliation_replacements:\n  Alias: Long name\n", encoding="utf-8")
            apply_editorial([value], path)
        self.assertEqual(value.affiliations, {1: "Long name", 2: "Other"})
        self.assertEqual([a.affiliations for a in value.authors], [[1, 2], [1]])


if __name__ == "__main__":
    unittest.main()
