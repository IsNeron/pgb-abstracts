"""Explicit, reproducible editorial corrections, keyed by submission code.

Source/provenance fields remain untouched. Rules are applied after normalization;
the same rules can be reapplied to an already edited proceedings document.
"""

from __future__ import annotations

import copy
import re
from pathlib import Path
from typing import Any

import yaml

from .models import Author, Submission
from .richtext import inline_plain, normalize_richtext


def _slice_nodes(nodes: list[dict], start: int, end: int) -> list[dict]:
    result = []
    offset = 0
    for node in nodes:
        length = len(inline_plain(node))
        left, right = max(0, start - offset), min(length, end - offset)
        if right > left:
            part = copy.deepcopy(node)
            if node["type"] == "text":
                part["text"] = node["text"][left:right]
            elif node["type"] != "linebreak":
                part["children"] = _slice_nodes(node["children"], left, right)
            result.append(part)
        offset += length
    return result


def _paragraph(nodes: list[dict]) -> dict:
    return {"type": "paragraph", "children": nodes}


def _split_bullet_paragraphs(abstract: dict | None) -> None:
    if not abstract:
        return
    blocks = []
    for block in abstract["blocks"]:
        nodes = block["children"]
        text = "".join(inline_plain(node) for node in nodes)
        boundaries = sorted(
            {0, len(text), *(m.start() for m in re.finditer(r"(?<!\S)•(?=\s)", text))}
        )
        for start, end in zip(boundaries, boundaries[1:], strict=False):
            if text[start:end].strip():
                blocks.append(_paragraph(_slice_nodes(nodes, start, end)))
    abstract["blocks"] = blocks


def _split_at_prefixes(abstract: dict | None, prefixes: list[str]) -> None:
    """Reviewed boundaries for inline lists and unnumbered bibliography entries."""
    if not abstract or not prefixes:
        return
    blocks = []
    for block in abstract["blocks"]:
        nodes = block["children"]
        text = "".join(inline_plain(node) for node in nodes)
        offsets = {0, len(text)}
        for prefix in prefixes:
            pattern = r"\s+".join(re.escape(word) for word in prefix.split())
            offsets.update(match.start() for match in re.finditer(pattern, text))
        boundaries = sorted(offsets)
        for start, end in zip(boundaries, boundaries[1:], strict=False):
            if text[start:end].strip():
                blocks.append(_paragraph(_slice_nodes(nodes, start, end)))
    abstract["blocks"] = blocks


def _move_funding(abstract: dict | None, marker: str, end_marker: str | None = None) -> None:
    if not abstract:
        return
    body, funding = [], []
    for block in abstract["blocks"]:
        nodes = block["children"]
        text = "".join(inline_plain(n) for n in nodes)
        start = text.find(marker)
        if start < 0:
            body.append(block)
            continue
        # A bibliography can follow the funding sentence in the same paragraph.
        references = re.search(r"\b(?:Литература|Список литературы)\b", text[start:])
        end = start + references.start() if references else len(text)
        if end_marker and (boundary := text.find(end_marker, start)) >= 0:
            end = min(end, boundary)
        if text[:start].strip():
            body.append(_paragraph(_slice_nodes(nodes, 0, start)))
        selected = _slice_nodes(nodes, start, end)
        # Avoid accumulating nested italics when reapplying a correction.
        if len(selected) != 1 or selected[0]["type"] != "italic":
            selected = [{"type": "italic", "children": selected}]
        funding.append(_paragraph(selected))
        if text[end:].strip():
            body.append(_paragraph(_slice_nodes(nodes, end, len(text))))
    abstract["blocks"] = body + funding


def _replace_text(node: Any, replacements: dict[str, str]) -> None:
    if isinstance(node, dict):
        if node.get("type") == "text":
            for old, new in replacements.items():
                node["text"] = node["text"].replace(old, new)
        for key in ("children", "blocks"):
            for child in node.get(key, []):
                _replace_text(child, replacements)


def _italicize(node: dict, phrase: str) -> None:
    for key in ("children", "blocks"):
        output = []
        for child in node.get(key, []):
            if child.get("type") == "text" and phrase in child["text"]:
                parts = child["text"].split(phrase)
                for index, part in enumerate(parts):
                    if index:
                        output.append(
                            {"type": "italic", "children": [{"type": "text", "text": phrase}]}
                        )
                    if part:
                        output.append({"type": "text", "text": part})
            else:
                if child.get("type") != "italic":
                    _italicize(child, phrase)
                output.append(child)
        if key in node:
            node[key] = output


def apply_editorial(submissions: list[Submission], path: Path | None) -> None:
    if path is None:
        return
    rules = yaml.safe_load(path.read_text(encoding="utf-8"))
    replacements = rules.get("affiliation_replacements", {})
    for submission in submissions:
        rule = rules.get("submissions", {}).get(submission.code, {})
        if "authors" in rule:
            # Retain known emails and speaker roles from the original author list.
            previous = {a.name: a for a in submission.authors}
            submission.authors = [
                Author(
                    name=a["name"],
                    affiliations=a["affiliations"],
                    role=a.get("role", "coauthor"),
                    email=previous[a["name"]].email if a["name"] in previous else None,
                )
                for a in rule["authors"]
            ]
        affiliations = rule.get("affiliations", submission.affiliations)
        unique, remap = {}, {}
        for old_id, name in affiliations.items():
            name = replacements.get(name, name)
            if name not in unique.values():
                unique[len(unique) + 1] = name
            remap[old_id] = next(k for k, v in unique.items() if v == name)
        submission.affiliations = unique
        for author in submission.authors:
            author.affiliations = list(dict.fromkeys(remap[i] for i in author.affiliations))
        if "keywords" in rule:
            submission.keywords = rule["keywords"][:]
        if "abstract_markup" in rule:
            submission.abstract = normalize_richtext(rule["abstract_markup"])
        _replace_text(submission.abstract, rule.get("text_replacements", {}))
        _split_at_prefixes(submission.abstract, rule.get("paragraph_starts", []))
        if rule.get("split_bullet_list"):
            _split_bullet_paragraphs(submission.abstract)
        for phrase in rule.get("italic_phrases", []):
            if submission.abstract:
                _italicize(submission.abstract, phrase)
        for marker in rule.get("funding_markers", []):
            _move_funding(
                submission.abstract, marker, rule.get("funding_end_markers", {}).get(marker)
            )
        # Old parser diagnostics refer to the uncorrected fields in provenance.
        if rule.get("clear_resolved_issues"):
            resolved = set(rule["clear_resolved_issues"])
            submission.normalization_issues = [
                issue for issue in submission.normalization_issues if issue.type not in resolved
            ]
