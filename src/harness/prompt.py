"""Stable rendering with the query last."""

from harness.config import digest
from harness.corpus import Canary, Corpus, Query


def build_prompt(corpus: Corpus, query: Query | Canary) -> tuple[str, str, str, str]:
    sections = []
    for doc in sorted(corpus.documents, key=lambda d: d.id):
        sections.append(
            f"[DOC id={doc.id} | title={doc.title}"
            f" | effective_date={doc.effective_date.isoformat()}"
            f" | status={doc.status}]\n{doc.body}"
        )
    user = "\n\n".join(sections) + f"\n\n{query.text}"
    return corpus.system, user, digest(corpus.system), digest(corpus.system + user)
