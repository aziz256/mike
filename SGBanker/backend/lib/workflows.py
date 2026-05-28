"""
Built-in workflow templates (column presets) for common document review types.
These mirror Mike's BUILT_IN_WORKFLOWS for the tabular feature.
"""

from __future__ import annotations

BUILT_IN_WORKFLOWS: list[dict] = [
    {
        "id": "builtin-nda",
        "title": "NDA Review",
        "type": "tabular",
        "columns_config": [
            {"index": 0, "name": "Parties",          "format": "bulleted_list", "prompt": 'List all parties to this agreement. For each party, state their full legal name, entity type, and defined role, e.g.:\n* ABC Corp, a Delaware corporation ("Company")\n* John Smith ("Disclosing Party")\nOne party per bullet. No additional commentary.'},
            {"index": 1, "name": "Effective Date",   "format": "date",          "prompt": 'State only the effective date of this agreement in DD Mon YYYY format, e.g. "2 Jan 2026". If not explicitly stated, write "Not specified".'},
            {"index": 2, "name": "Confidential Info Definition", "format": "text", "prompt": "Summarise the definition of Confidential Information: what is included, what is excluded, and any notable carve-outs."},
            {"index": 3, "name": "Term",             "format": "text",          "prompt": 'State only the duration or term of this agreement in a concise form, e.g. "2 years", "perpetual". No other text.'},
            {"index": 4, "name": "Governing Law",    "format": "text",          "prompt": 'State only the governing law of this agreement using the short-form jurisdiction name, e.g. "New York Law", "English Law". No other text.'},
            {"index": 5, "name": "Mutual / One-Way", "format": "yes_no",        "prompt": "Is this NDA mutual (both parties share obligations) or one-way (only one party is bound)? Answer Yes for mutual, No for one-way."},
        ],
    },
    {
        "id": "builtin-loan",
        "title": "Loan Agreement Review",
        "type": "tabular",
        "columns_config": [
            {"index": 0, "name": "Borrower",         "format": "text",          "prompt": "State the full legal name and entity type of the Borrower."},
            {"index": 1, "name": "Lender",           "format": "text",          "prompt": "State the full legal name and entity type of the Lender."},
            {"index": 2, "name": "Facility Amount",  "format": "monetary_amount","prompt": "State the total facility or loan amount, including currency symbol. If a range or multiple tranches, list each."},
            {"index": 3, "name": "Currency",         "format": "currency",       "prompt": "State the currency of the facility."},
            {"index": 4, "name": "Interest Rate",    "format": "text",           "prompt": "State the interest rate or margin. Include whether it is fixed or floating and the reference rate if applicable (e.g. SOFR + 2%)."},
            {"index": 5, "name": "Maturity Date",    "format": "date",           "prompt": "State only the maturity or repayment date in DD Month YYYY format."},
            {"index": 6, "name": "Governing Law",    "format": "text",           "prompt": 'State only the governing law using the short-form jurisdiction name, e.g. "English Law". No other text.'},
            {"index": 7, "name": "Security",         "format": "text",           "prompt": "Summarise the security or collateral package: what assets are secured, by whom, and the type of security interest."},
        ],
    },
    {
        "id": "builtin-employment",
        "title": "Employment Contract Review",
        "type": "tabular",
        "columns_config": [
            {"index": 0, "name": "Employee",         "format": "text",          "prompt": "State the full name of the employee."},
            {"index": 1, "name": "Job Title",        "format": "text",          "prompt": "State the job title or position as written in the contract."},
            {"index": 2, "name": "Start Date",       "format": "date",          "prompt": "State only the employment start date in DD Month YYYY format."},
            {"index": 3, "name": "Base Salary",      "format": "monetary_amount","prompt": "State the base salary or wage, including currency and period (e.g. $120,000 per year)."},
            {"index": 4, "name": "Notice Period",    "format": "text",          "prompt": "State the notice period required to terminate employment, for both employer and employee if different."},
            {"index": 5, "name": "Non-Compete",      "format": "yes_no",        "prompt": "Does the contract contain a non-compete or non-solicitation obligation binding on the employee after termination?"},
            {"index": 6, "name": "Governing Law",    "format": "text",          "prompt": 'State only the governing law using the short-form jurisdiction name, e.g. "New York Law". No other text.'},
        ],
    },
    {
        "id": "builtin-spa",
        "title": "Share Purchase Agreement Review",
        "type": "tabular",
        "columns_config": [
            {"index": 0, "name": "Buyer",            "format": "text",          "prompt": "State the full legal name and entity type of the Buyer."},
            {"index": 1, "name": "Seller(s)",        "format": "bulleted_list", "prompt": "List all Sellers with their full legal names. One seller per bullet."},
            {"index": 2, "name": "Target Company",   "format": "text",          "prompt": "State the full legal name and jurisdiction of incorporation of the target company."},
            {"index": 3, "name": "Purchase Price",   "format": "monetary_amount","prompt": "State the total purchase price or consideration, including currency. If deferred or contingent, note the maximum."},
            {"index": 4, "name": "Completion Date",  "format": "date",          "prompt": "State only the completion or closing date in DD Month YYYY format."},
            {"index": 5, "name": "Conditions Precedent", "format": "bulleted_list", "prompt": "List all conditions precedent to completion. One condition per bullet, concise."},
            {"index": 6, "name": "Warranty Claim Deadline", "format": "date",   "prompt": "State the deadline by which warranty claims must be notified, in DD Month YYYY format. If given as a period rather than a date, state the period."},
            {"index": 7, "name": "Governing Law",    "format": "text",          "prompt": 'State only the governing law using the short-form jurisdiction name. No other text.'},
        ],
    },
    {
        "id": "builtin-lease",
        "title": "Lease Agreement Review",
        "type": "tabular",
        "columns_config": [
            {"index": 0, "name": "Landlord",         "format": "text",          "prompt": "State the full legal name of the Landlord."},
            {"index": 1, "name": "Tenant",           "format": "text",          "prompt": "State the full legal name of the Tenant."},
            {"index": 2, "name": "Premises",         "format": "text",          "prompt": "Describe the premises: address, floor, area (sq ft or sq m), and any included car parks or storage."},
            {"index": 3, "name": "Lease Start",      "format": "date",          "prompt": "State only the lease commencement date in DD Month YYYY format."},
            {"index": 4, "name": "Lease End",        "format": "date",          "prompt": "State only the lease expiry or end date in DD Month YYYY format."},
            {"index": 5, "name": "Annual Rent",      "format": "monetary_amount","prompt": "State the annual rent, including currency. If subject to review, note the review mechanism."},
            {"index": 6, "name": "Break Clause",     "format": "yes_no",        "prompt": "Does the lease contain a break clause entitling either party to terminate early?"},
            {"index": 7, "name": "Governing Law",    "format": "text",          "prompt": 'State only the governing law using the short-form jurisdiction name. No other text.'},
        ],
    },
]
