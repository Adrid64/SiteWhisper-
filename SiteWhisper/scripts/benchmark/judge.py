"""Evaluación de las respuestas del RAG con un modelo de lenguaje como juez (LLM-as-a-judge).

Para cada pregunta del banco de pruebas se recuperan los fragmentos y se genera la
respuesta igual que en la aplicación (búsqueda híbrida con multilingual-e5-small y el
modelo por defecto). Después, otro modelo compara esa respuesta con la
respuesta de referencia escrita a mano y con los fragmentos recuperados, y puntúa
de 1 a 5 cuatro criterios:

- Grounding: la respuesta se apoya en los fragmentos recuperados.
- Faithfulness: no inventa datos.
- Completeness: responde a todo lo que se pregunta.
- Nuggets: incluye los datos clave de la respuesta de referencia.

El juez es un modelo de otra familia (gpt-oss-120b, servido por Groq), para que no
favorezca las respuestas de Gemini ni se evalúe a sí mismo. Su salida se valida con un
esquema de Pydantic (salida estructurada de LangChain). Las respuestas y los veredictos
se guardan en results/judge.json: si se vuelve a ejecutar, solo se piden los que faltan,
y se vuelven a juzgar los que emitió otro juez.

Con --lang en se evalúan las preguntas en inglés (questions_en.json, corpus_en/), con las
instrucciones en inglés de la aplicación, y los resultados van a results/judge_en.json.

Uso (las claves GEMINI_API_KEY y GROQ_API_KEY se leen del .env de SiteWhisper):
    python scripts/benchmark/judge.py            # genera, juzga y escribe el informe
    python scripts/benchmark/judge.py --report   # solo rehace el informe con lo guardado
    python scripts/benchmark/judge.py --lang en  # lo mismo con las preguntas en inglés
"""

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Literal

import chromadb
import numpy as np
from dotenv import load_dotenv
from langchain_core.prompts import ChatPromptTemplate
from langchain_core.rate_limiters import InMemoryRateLimiter
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.i18n import translate
from app.llm.catalog import DEFAULT_MODEL
from app.llm.factory import GROQ_BASE_URL
from app.models.RagModel import RagAnswer
from app.services.EmbeddingsService import EmbeddingsService
from app.services.KeywordSearchService import KeywordSearchService
from app.services.RagService import RagService, number_sources
from app.repositories.ChunkRepository import ChunkRepository
from evaluate import (
    MODELS,
    OWNER,
    RESULTS_DIR,
    bootstrap_ci,
    chunk_corpus,
    load_corpus,
    load_questions,
)

JUDGE_MODEL = "openai/gpt-oss-120b"
EMBEDDING_MODEL = MODELS["multilingual-e5-small (actual)"]
CRITERIA = ("Grounding", "Faithfulness", "Completeness", "Nuggets")
# El plan gratuito de Groq admite 8000 tokens por minuto y cada evaluación ocupa unos
# 5000, así que al juez se le hace una petición por minuto
REQUESTS_PER_MINUTE = 1

# Prompt del juez
JUDGE_PROMPT = ChatPromptTemplate.from_template(
    """You are an expert evaluator of generated text. Your task is to assess a system-generated answer against a human reference answer, taking into account the retrieved passages that were used to generate it. The human reference represents the gold standard for evaluation.

- Original Question: {question}

- Retrieved Passages:

{passages}

- Generated Answer:

{answer}

- Reference Answer:

{reference}

Objective: Compare the generated answer to the reference answer according to the following criteria:

- Grounding: Is the answer properly supported by the provided sources or evidence?
- Faithfulness: Does the answer avoid hallucinations or fabricated content?
- Completeness: Does the answer address all relevant aspects of the question?
- Nuggets: Are key atomic facts correctly included?

Give each criterion a score from 1 to 5 and brief comments in Spanish."""  # noqa: E501
)


class CriterionScore(BaseModel):
    criterion: Literal["Grounding", "Faithfulness", "Completeness", "Nuggets"]
    score: int = Field(ge=1, le=5, description="numeric rating from 1 to 5")
    comments: str = Field(description="brief explanatory remarks for the given criterion")


class Evaluation(BaseModel):
    question: str = Field(description="the input question")
    criteria: list[CriterionScore] = Field(description="one item per evaluation criterion")


def build_rag(corpus: dict[str, list[dict]]) -> tuple[RagService, dict[str, int]]:
    """Crea un RAG igual que el de la aplicación, con todo el corpus indexado."""
    roots = {source: index for index, source in enumerate(corpus, start=1)}
    embeddings = EmbeddingsService(EMBEDDING_MODEL)
    store = ChunkRepository(chromadb.EphemeralClient(), collection_name="judge")
    for source, source_chunks in chunk_corpus(corpus).items():
        texts = [text for text, _ in source_chunks]
        store.add(
            texts,
            embeddings.embed_documents(texts),
            [m for _, m in source_chunks],
            OWNER,
            roots[source],
            False,
        )
    return RagService(store, embeddings, KeywordSearchService(store)), roots


async def generate(rag: RagService, question: str, root: int, lang: str) -> str:
    """
    Devuelve la respuesta completa del RAG: el texto del RagAnswer con el que termina el
    streaming.
    """
    answer = None
    async for part in rag.generate_answer_stream(question, OWNER, root, DEFAULT_MODEL, lang=lang):
        if isinstance(part, RagAnswer):
            answer = part
    # Si el modelo falla, RagService devuelve el error como texto, y eso no se puede juzgar como
    # respuesta
    if translate(lang, "chat.internal_error", error="") in answer.text:
        raise RuntimeError(f"Error al generar la respuesta: {answer.text}")
    return answer.text


def run(
    questions: list[dict],
    corpus: dict[str, list[dict]],
    results: dict,
    results_file: Path,
    lang: str,
) -> None:
    """
    Genera la respuesta de cada pregunta pendiente y la puntúa con el juez.

    Los resultados se guardan en ``results_file`` después de cada pregunta.
    """
    rag, roots = build_rag(corpus)
    # El juez se crea aquí directamente, porque no es uno de los modelos de la aplicación
    limiter = InMemoryRateLimiter(
        requests_per_second=REQUESTS_PER_MINUTE / 60, check_every_n_seconds=1
    )
    model = ChatOpenAI(
        model=JUDGE_MODEL,
        base_url=GROQ_BASE_URL,
        api_key=os.getenv("GROQ_API_KEY"),
        rate_limiter=limiter,
        max_retries=6,
    )
    judge = JUDGE_PROMPT | model.with_structured_output(Evaluation)

    for q in questions:
        entry = results.setdefault(q["id"], {})
        if entry.get("judge") == JUDGE_MODEL:
            continue
        print(f"{q['id']}: {q['question']}", flush=True)
        chunks = rag.retrieve_chunks(q["question"], OWNER, roots[q["source"]])
        if "answer" not in entry:
            entry["answer"] = asyncio.run(generate(rag, q["question"], roots[q["source"]], lang))
        evaluation = judge.invoke({
            "question": q["question"],
            "passages": number_sources(chunks).text,
            "answer": entry["answer"],
            "reference": q["answer"],
        })
        if sorted(c.criterion for c in evaluation.criteria) != sorted(CRITERIA):
            raise ValueError(f"{q['id']}: el juez no ha puntuado los cuatro criterios")
        entry["judge"] = JUDGE_MODEL
        entry["evaluation"] = evaluation.model_dump()
        # Se guarda tras cada pregunta para no perder lo hecho si se corta
        results_file.write_text(
            json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8"
        )


def scores(results: dict, ids: list[str], criterion: str) -> list[int]:
    """Devuelve las puntuaciones de un criterio en las preguntas indicadas."""
    return [
        next(
            c["score"] for c in results[i]["evaluation"]["criteria"] if c["criterion"] == criterion
        )
        for i in ids
    ]


def write_report(questions: list[dict], results: dict, report_file: Path) -> None:
    """
    Escribe el informe con la media de cada criterio, en total y por tipo de pregunta, y las
    preguntas con alguna puntuación baja.
    """
    groups = {"Todas": [q["id"] for q in questions]}
    for question_type, label in (("exacta", "Exactas"), ("conceptual", "Conceptuales")):
        groups[label] = [q["id"] for q in questions if q["type"] == question_type]

    lines = [
        "# Evaluación de las respuestas con un LLM como juez",
        "",
        f"{len(questions)} preguntas. Respuestas generadas con {DEFAULT_MODEL} (búsqueda híbrida, "
        f"multilingual-e5-small) y juzgadas por {JUDGE_MODEL} "
        "frente a la respuesta de referencia. "
        "Puntuación de 1 a 5; entre corchetes, el intervalo de confianza del 95 % de la media.",
        "",
        "| Criterio | " + " | ".join(groups) + " | Puntuación ≥ 4 |",
        "|---|" + "---|" * len(groups) + "---|",
    ]
    for criterion in CRITERIA:
        cells = []
        for ids in groups.values():
            values = scores(results, ids, criterion)
            low, high = bootstrap_ci(values)
            cells.append(f"{np.mean(values):.2f} [{low:.2f}–{high:.2f}]")
        good = np.mean([s >= 4 for s in scores(results, groups["Todas"], criterion)])
        lines.append(f"| {criterion} | " + " | ".join(cells) + f" | {good:.0%} |")

    low_scored = [
        (q, results[q["id"]]) for q in questions
        if min(c["score"] for c in results[q["id"]]["evaluation"]["criteria"]) <= 2
    ]
    if low_scored:
        lines += ["", "Preguntas con algún criterio puntuado con 2 o menos:", ""]
        for q, entry in low_scored:
            worst = [c for c in entry["evaluation"]["criteria"] if c["score"] <= 2]
            notes = "; ".join(f"{c['criterion']} {c['score']}: {c['comments']}" for c in worst)
            lines.append(f"- {q['id']} · {q['question']} — {notes}")

    report_file.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    """Evalúa las preguntas (o rehace solo el informe con ``--report``) y escribe el informe."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--limit", type=int, help="evalúa solo las N primeras preguntas (para probar)"
    )
    parser.add_argument(
        "--report", action="store_true", help="solo rehace el informe con los resultados guardados"
    )
    parser.add_argument(
        "--lang", choices=("es", "en"), default="es", help="idioma de las preguntas y del corpus"
    )
    args = parser.parse_args()

    load_dotenv(Path(__file__).resolve().parents[2] / ".env")
    if args.lang == "en":
        import evaluate_en

        questions, corpus_loader, suffix = (
            evaluate_en.load_questions(),
            evaluate_en.load_corpus,
            "_en",
        )
    else:
        questions, corpus_loader, suffix = load_questions(), load_corpus, ""
    results_file, report_file = (
        RESULTS_DIR / f"judge{suffix}.json",
        RESULTS_DIR / f"judge{suffix}.md",
    )

    results = json.loads(results_file.read_text(encoding="utf-8")) if results_file.exists() else {}
    if not args.report:
        run(questions[:args.limit], corpus_loader(), results, results_file, args.lang)
    write_report(
        [q for q in questions if results.get(q["id"], {}).get("judge") == JUDGE_MODEL],
        results,
        report_file,
    )
    print(report_file.read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
