"""Writes the demonstration corpus as a Git repository with tagged versions.

All instruments are FICTIONAL, written for this project. They are not law.

Each release is expressed as edits to the previous one, so every tag differs from its
parent only in the sections that were "amended". Usage::

    python corpus-seed/build.py .corpus-repo
"""

import json
import os
import subprocess
import sys
from pathlib import Path

NOTICE = "Fictional instrument written for software demonstration. Not law."


def section(number, title, effective, *paragraphs, status=None):
    meta = f"Effective: {effective}\n" + (f"Status: {status}\n" if status else "")
    return {"number": number, "text": f"## Section {number}: {title}\n{meta}\n"
            + "\n\n".join(paragraphs) + "\n"}


def document(name, *sections):
    return {"name": name, "sections": {s["number"]: s["text"] for s in sections}}


def render(doc):
    return f"# {doc['name']}\n\n{NOTICE}\n\n" + "\n".join(doc["sections"].values())


E = "2023-01-01"

BASE = {
    "law/digital-records-act.md": document(
        "Digital Records Act",
        section(1, "Scope", E,
                "This Act applies to every organisation that stores personal data in electronic "
                "form while providing a service to residents."),
        section(2, "Definitions", E,
                "A controller is an organisation that decides why and how personal data is "
                "processed.",
                "An access log is a record of who viewed or changed personal data, and when."),
        section(3, "Consent", E,
                "A controller must obtain consent that is free, specific and informed before "
                "processing personal data.",
                "A person may withdraw consent at any time, and withdrawal must be as easy as "
                "giving consent."),
        section(4, "Right of access", E,
                "A person may request a copy of their personal data.",
                "The controller must answer an access request within 30 days of receiving it."),
        section(5, "Retention of access logs", E,
                "A controller must retain access logs for 180 days.",
                "After that period the logs must be deleted unless an investigation is open."),
        section(6, "Breach notification", E,
                "A controller must notify the Records Authority of a data breach within 72 hours "
                "of becoming aware of it.",
                "Affected persons must be informed without undue delay when the breach is likely "
                "to cause them harm."),
        section(7, "Paper register", E,
                "A controller must keep a paper register of all processing activities."),
        section(8, "Penalties", E,
                "The Records Authority may impose a penalty of up to 2 percent of annual "
                "turnover for a breach of this Act."),
    ),
    "law/consumer-contracts-code.md": document(
        "Consumer Contracts Code",
        section(1, "Application", E,
                "This Code governs contracts between a trader and a consumer for goods or "
                "services."),
        section(2, "Plain language", E,
                "A trader must write contract terms in plain and intelligible language."),
        section(3, "Cancellation of distance contracts", E,
                "A consumer may cancel a contract made online or by telephone within 14 days "
                "without giving a reason."),
        section(4, "Refunds", E,
                "A trader must refund all payments within 14 days after a valid cancellation."),
        section(5, "Unfair terms", E,
                "A term that causes a significant imbalance to the detriment of the consumer is "
                "unfair and does not bind the consumer."),
        section(6, "Delivery", E,
                "Unless the parties agree otherwise, a trader must deliver goods within 30 days "
                "of the contract."),
    ),
    "finance/digital-lending-directions.md": document(
        "Digital Lending Directions",
        section(1, "Applicability", E,
                "These Directions apply to regulated lenders that offer loans through a website "
                "or a mobile application."),
        section(2, "Key fact statement", E,
                "A lender must give the borrower a key fact statement showing the annual "
                "percentage rate and all fees before the loan agreement is signed."),
        section(3, "Cooling-off period", E,
                "A borrower may exit a digital loan during a cooling-off period of 3 days by "
                "repaying the principal and the proportionate interest without any penalty."),
        section(4, "Disbursal", E,
                "Loan amounts must be disbursed directly into the bank account of the borrower, "
                "and not through an account of a third party."),
        section(5, "Grievance redressal", E,
                "A lender must appoint a grievance officer, and a complaint must be resolved "
                "within 30 days."),
        section(6, "Penal charges", E,
                "Penal charges for late repayment must be disclosed in advance and must not be "
                "added to the principal for computing further interest."),
    ),
    "finance/prudential-capital-rules.md": document(
        "Prudential Capital Rules",
        section(1, "Minimum capital ratio", E,
                "A bank must maintain a capital to risk-weighted assets ratio of at least 9 "
                "percent at all times."),
        section(2, "Liquidity coverage", E,
                "A bank must hold high quality liquid assets covering at least 100 percent of "
                "net cash outflows over 30 days."),
        section(3, "Large exposures", E,
                "The exposure of a bank to a single counterparty must not exceed 20 percent of "
                "its eligible capital base."),
        section(4, "Customer identification", E,
                "A bank must verify the identity of every customer before opening an account, "
                "and must review the records of high risk customers every 2 years."),
        section(5, "Suspicious transaction reports", E,
                "A suspicious transaction must be reported to the Financial Intelligence Office "
                "within 7 days of the finding."),
    ),
}

# Each release: (tag, branch, parent branch, as-of date, {path: {section: new text or None}})
RELEASES = [
    ("v2024.1", "main", None, "2024-01-01", {}),
    ("v2024.2", "main", None, "2024-07-01", {
        "law/digital-records-act.md": {
            5: section(5, "Retention of access logs", "2024-07-01",
                       "A controller must retain access logs for 365 days.",
                       "After that period the logs must be deleted unless an investigation is "
                       "open."),
            7: section(7, "Paper register", E,
                       "A controller must keep a paper register of all processing activities.",
                       status="repealed"),
        },
        "finance/digital-lending-directions.md": {
            3: section(3, "Cooling-off period", "2024-07-01",
                       "A borrower may exit a digital loan during a cooling-off period of 5 days "
                       "by repaying the principal and the proportionate interest without any "
                       "penalty."),
        },
    }),
    # The live demo amendment: changes exactly one file.
    ("v2025.1", "demo/amendment", "main", "2025-01-01", {
        "law/digital-records-act.md": {
            6: section(6, "Breach notification", "2025-01-01",
                       "A controller must notify the Records Authority of a data breach within "
                       "48 hours of becoming aware of it.",
                       "Affected persons must be informed without undue delay when the breach is "
                       "likely to cause them harm."),
        },
    }),
    # Seeded bad amendment: replacements dated far in the future make the provisions in
    # force disappear, and another provision is deleted outright.
    ("v2025.2-bad", "demo/bad-amendment", "demo/amendment", "2025-06-01", {
        "finance/digital-lending-directions.md": {
            2: section(2, "Key fact statement", "2035-01-01", "To be decided."),
            3: section(3, "Cooling-off period", "2035-01-01", "To be decided."),
        },
        "finance/prudential-capital-rules.md": {1: None},
        "law/digital-records-act.md": {4: None},
    }),
]


def git(repo: Path, *args: str) -> str:
    env = {
        **os.environ,
        "GIT_AUTHOR_NAME": "LexLedger Corpus", "GIT_AUTHOR_EMAIL": "corpus@lexledger.invalid",
        "GIT_COMMITTER_NAME": "LexLedger Corpus",
        "GIT_COMMITTER_EMAIL": "corpus@lexledger.invalid",
    }
    return subprocess.run(
        ["git", "-C", str(repo), "-c", "core.autocrlf=false", "-c", "commit.gpgsign=false",
         "-c", "tag.gpgsign=false", *args],
        check=True, capture_output=True, text=True, env=env,
    ).stdout


def build(target: Path) -> None:
    if (target / ".git").exists():
        print(f"{target} already contains a repository; leaving it unchanged")
        return
    target.mkdir(parents=True, exist_ok=True)
    git(target, "init", "-q", "-b", "main")
    states = {"main": BASE}
    current = "main"
    for tag, branch, parent, as_of, edits in RELEASES:
        if branch != current:
            git(target, "checkout", "-q", "-b", branch, parent)
            states[branch] = states[parent]
            current = branch
        docs = {
            path: {"name": d["name"], "sections": dict(d["sections"])}
            for path, d in states[branch].items()
        }
        for path, changes in edits.items():
            for number, replacement in changes.items():
                if replacement is None:
                    del docs[path]["sections"][number]
                else:
                    docs[path]["sections"][number] = replacement["text"]
        states[branch] = docs
        for path, doc in docs.items():
            file = target / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(render(doc), encoding="utf-8", newline="\n")
        (target / "corpus.json").write_text(
            json.dumps({"asOf": as_of}, indent=2) + "\n", encoding="utf-8", newline="\n"
        )
        git(target, "add", "-A")
        git(target, "commit", "-q", "--date", f"{as_of}T00:00:00Z", "-m", f"corpus: {tag}")
        git(target, "tag", "-a", tag, "-m", f"Corpus {tag}, as of {as_of}")
    git(target, "checkout", "-q", "main")
    print(f"corpus repository created at {target} with tags "
          + ", ".join(r[0] for r in RELEASES))


if __name__ == "__main__":
    build(Path(sys.argv[1] if len(sys.argv) > 1 else ".corpus-repo"))
