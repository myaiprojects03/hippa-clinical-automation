"""Module 4B: SOP RAG copilot. Local fastembed + pgvector retrieval, Groq grounded answer."""

import asyncio
import re
from functools import lru_cache
from pathlib import Path

from fastembed import TextEmbedding
from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import SopChunk
from app.schemas.sop import SopAnswer, SopCitation
from app.security.presidio import redact_phi
from app.services.llm_client import LlmClient

SOP_DIR = Path(__file__).resolve().parents[2] / "data" / "sops"
EMBED_MODEL = "BAAI/bge-small-en-v1.5"
TOP_K = 4

SYSTEM_PROMPT = (
    "You are the clinic's internal SOP copilot. Answer ONLY from the numbered SOP excerpts. "
    "Cite every claim with its source number in square brackets, e.g. [2]. "
    "If the excerpts do not answer the question, say exactly: "
    '"The clinic SOPs do not cover this." Be concise. Plain text only, no markdown.'
)


@lru_cache
def _model() -> TextEmbedding:
    return TextEmbedding(EMBED_MODEL)


def chunk_markdown(text: str) -> tuple[str, list[tuple[str, str]]]:
    """Split an SOP into (title, [(section, body)]) on '#'/'##' headings."""
    title_match = re.search(r"^# (.+)$", text, re.M)
    title = title_match.group(1).strip() if title_match else "Untitled SOP"
    sections = []
    for part in re.split(r"^## ", text, flags=re.M)[1:]:
        heading, _, body = part.partition("\n")
        if body.strip():
            sections.append((heading.strip(), body.strip()))
    return title, sections


async def ingest_sops(db: AsyncSession, sop_dir: Path = SOP_DIR) -> int:
    """Re-embed every SOP (idempotent: replaces all chunks)."""
    rows: list[SopChunk] = []
    for path in sorted(sop_dir.glob("*.md")):
        title, sections = chunk_markdown(path.read_text(encoding="utf-8"))
        for section, body in sections:
            rows.append(
                SopChunk(doc_title=title, section=section, source_file=path.name, content=body)
            )
    # Embed title + section + body so short sections still retrieve well.
    texts = [f"{r.doc_title} - {r.section}\n{r.content}" for r in rows]
    vectors = await asyncio.to_thread(lambda: [v.tolist() for v in _model().embed(texts)])
    for row, vec in zip(rows, vectors, strict=True):
        row.embedding = vec

    await db.execute(delete(SopChunk))
    db.add_all(rows)
    await db.commit()
    return len(rows)


async def ensure_sops_ingested(db: AsyncSession) -> None:
    if not await db.scalar(select(func.count()).select_from(SopChunk)):
        await ingest_sops(db)


async def retrieve(db: AsyncSession, question: str, k: int = TOP_K) -> list[SopChunk]:
    vec = await asyncio.to_thread(lambda: next(iter(_model().query_embed(question))).tolist())
    stmt = select(SopChunk).order_by(SopChunk.embedding.cosine_distance(vec)).limit(k)
    return list((await db.scalars(stmt)).all())


async def query_sop_copilot(
    db: AsyncSession, question: str, *, llm: LlmClient | None = None
) -> SopAnswer:
    clean_question, _ = redact_phi(question)  # LLM boundary: never send identifiers
    chunks = await retrieve(db, clean_question)
    context = "\n\n".join(
        f"[{i}] {c.doc_title} — {c.section}\n{c.content}" for i, c in enumerate(chunks, 1)
    )
    answer = await (llm or LlmClient()).generate_text(
        system_prompt=SYSTEM_PROMPT,
        user_prompt=f"SOP excerpts:\n{context}\n\nQuestion: {clean_question}",
    )
    # Handles "[2]" and "[1, 3]".
    groups = re.findall(r"\[([\d,\s]+)\]", answer)
    refs = {int(n) for group in groups for n in re.findall(r"\d+", group)}
    cited = sorted(n for n in refs if 1 <= n <= len(chunks))
    return SopAnswer(
        answer=answer,
        citations=[
            SopCitation(
                ref=n,
                doc_title=chunks[n - 1].doc_title,
                section=chunks[n - 1].section,
                source_file=chunks[n - 1].source_file,
                excerpt=chunks[n - 1].content[:300],
            )
            for n in cited
        ],
    )
