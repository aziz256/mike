"""
Column format prompt suffixes — mirrors Mike's formatPromptSuffix() in tabular.ts.
"""

from __future__ import annotations

COLUMN_FORMATS = [
    {"value": "text",            "label": "Free Text"},
    {"value": "bulleted_list",   "label": "Bulleted List"},
    {"value": "number",          "label": "Number"},
    {"value": "percentage",      "label": "Percentage"},
    {"value": "monetary_amount", "label": "Monetary Amount"},
    {"value": "currency",        "label": "Currency"},
    {"value": "yes_no",          "label": "Yes / No"},
    {"value": "date",            "label": "Date"},
    {"value": "tag",             "label": "Tags"},
]


def format_prompt_suffix(fmt: str | None, tags: list[str] | None = None) -> str:
    if fmt == "bulleted_list":
        return (
            ' The "summary" field in your JSON response must be a markdown bulleted list only — '
            'no prose. Format: each item on its own line, prefixed with "* " (asterisk + single space).'
        )
    if fmt == "number":
        return ' The "summary" field in your JSON response must be a single number only. No units or explanation.'
    if fmt == "percentage":
        return ' The "summary" field in your JSON response must be a single percentage value only (e.g. 42%). No explanation.'
    if fmt == "monetary_amount":
        return (
            ' The "summary" field in your JSON response must be the monetary value only, '
            'including currency symbol (e.g. $1,234.56). No explanation.'
        )
    if fmt == "currency":
        return (
            ' The "summary" field in your JSON response must contain only the currency code(s). '
            'Wrap each code in double square brackets, e.g. [[USD]] or [[EUR]]. No other text.'
        )
    if fmt == "yes_no":
        return (
            ' The "summary" field in your JSON response must be [[Yes]] or [[No]] only. '
            'The "reasoning" field MUST include an inline citation '
            '[[page:N||quote:verbatim excerpt ≤25 words]] pointing to the exact language '
            'in the document that supports the Yes/No answer.'
        )
    if fmt == "date":
        return (
            ' The "summary" field in your JSON response must be the date only in DD Month YYYY format '
            '(e.g. 1 January 2024). If a range, give both dates separated by an em dash. '
            'The "reasoning" field MUST include an inline citation '
            '[[page:N||quote:verbatim excerpt ≤25 words]] pointing to the exact place in the '
            'document where the date is found.'
        )
    if fmt == "tag" and tags:
        tag_list = ", ".join(f"[[{t}]]" for t in tags)
        return (
            f' The "summary" field in your JSON response must contain exactly one tag wrapped in '
            f'double square brackets. Available tags: {tag_list}. No other text. '
            f'The "reasoning" field MUST include an inline citation '
            f'[[page:N||quote:verbatim excerpt ≤25 words]] pointing to the exact language in the '
            f'document that supports the chosen tag.'
        )
    return ""
