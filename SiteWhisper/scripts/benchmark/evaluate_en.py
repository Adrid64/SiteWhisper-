"""Benchmark de la recuperación con contenido en inglés.

Mide la configuración de la aplicación (multilingual-e5-small, BM25 y búsqueda híbrida)
con 12 preguntas en inglés sobre las versiones en inglés de dos fuentes del corpus en
español, y la compara con las preguntas en español de esas mismas fuentes. Además prueba
BM25 con el stemmer del inglés, porque la aplicación usa siempre el de español.

Reutiliza las funciones de evaluate.py; los resultados en español se leen de
results/results.json, así que hay que haber ejecutado antes evaluate.py.

Uso:
    python scripts/benchmark/evaluate_en.py [--check]
"""

import argparse
import json
import sys
from pathlib import Path

import chromadb
import Stemmer

import evaluate as ev
from app.services.EmbeddingsService import EmbeddingsService
from app.services.KeywordSearchService import KeywordSearchService
from app.services.RagService import N_CONTEXT_CHUNKS, RagService
from app.repositories.ChunkRepository import ChunkRepository

HERE = Path(__file__).resolve().parent
MODEL = ev.MODELS["multilingual-e5-small (actual)"]
# Fuentes del corpus en español con su versión en inglés
SPANISH_SOURCES = ("sistema_solar", "union_europea")
SPANISH_CONFIGS = {
    "Vectorial": "Vectorial · multilingual-e5-small (actual)",
    "BM25 (stemmer en español)": "BM25",
    "Híbrida (stemmer en español)": "Híbrida · multilingual-e5-small (actual)",
}


class EnglishKeywordSearch(KeywordSearchService):
    """BM25 igual que el de la aplicación, pero con el stemmer del inglés."""

    def __init__(self, chunk_repository: ChunkRepository):
        """Igual que KeywordSearchService, pero con el stemmer del inglés."""
        super().__init__(chunk_repository)
        self._stemmer = Stemmer.Stemmer("english")


def load_corpus() -> dict[str, list[dict]]:
    """Carga las páginas de cada fuente del corpus en inglés, por nombre de fuente."""
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))["pages"]
        for path in sorted((HERE / "corpus_en").glob("*.json"))
    }


def load_questions() -> list[dict]:
    """Carga las preguntas en inglés, con su evidencia y su respuesta de referencia."""
    return json.loads((HERE / "questions_en.json").read_text(encoding="utf-8"))


def evaluate(questions: list[dict], corpus: dict[str, list[dict]]) -> dict:
    """Mide la búsqueda vectorial, y BM25 y la híbrida con el stemmer del español y del inglés."""
    roots = {source: index for index, source in enumerate(corpus, start=1)}
    embeddings = EmbeddingsService(MODEL)
    chunks = ev.chunk_corpus(corpus)
    store = ChunkRepository(chromadb.EphemeralClient(), collection_name="bench_en")
    for source, source_chunks in chunks.items():
        texts = [text for text, _ in source_chunks]
        store.add(
            texts,
            embeddings.embed_documents(texts),
            [m for _, m in source_chunks],
            ev.OWNER,
            roots[source],
            False,
        )
    qrels = ev.qrels_for(questions, store, roots)

    spanish_stemmer, english_stemmer = KeywordSearchService(store), EnglishKeywordSearch(store)
    # Los índices BM25 se construyen antes de medir, para que no cuenten en la latencia
    for search in (spanish_stemmer, english_stemmer):
        for root in roots.values():
            search.search("warm up", ev.OWNER, root, 1)

    vector = RagService(store, embeddings)
    hybrid_es = RagService(store, embeddings, spanish_stemmer)
    hybrid_en = RagService(store, embeddings, english_stemmer)
    # Cada configuración es una función que recibe la pregunta y la fuente y devuelve los
    # fragmentos
    runs = {
        "Vectorial": lambda q, root: vector.retrieve_chunks(q, ev.OWNER, root),
        "BM25 (stemmer en español)": lambda q, root: spanish_stemmer.search(
            q, ev.OWNER, root, N_CONTEXT_CHUNKS
        ),
        "BM25 (stemmer en inglés)": lambda q, root: english_stemmer.search(
            q, ev.OWNER, root, N_CONTEXT_CHUNKS
        ),
        "Híbrida (stemmer en español)": lambda q, root: hybrid_es.retrieve_chunks(
            q, ev.OWNER, root
        ),
        "Híbrida (stemmer en inglés)": lambda q, root: hybrid_en.retrieve_chunks(
            q, ev.OWNER, root
        ),
    }
    configs = {}
    for name, retrieve in runs.items():
        result = ev.run_config(questions, roots, retrieve)
        configs[name] = {
            "per_question": ev.per_question(qrels, result["run"]),
            "latency_ms": result["latency_ms"],
        }
    return configs


def spanish_baseline() -> dict:
    """
    Devuelve las métricas de las preguntas en español de las mismas fuentes, sacadas del
    benchmark en español.
    """
    raw = json.loads((ev.RESULTS_DIR / "results.json").read_text(encoding="utf-8"))["raw"][
        "configs"
    ]
    ids = [q["id"] for q in ev.load_questions() if q["source"] in SPANISH_SOURCES]
    return {"count": len(ids), "configs": {name: ev.metrics(raw[key]["per_question"], ids)
                                            for name, key in SPANISH_CONFIGS.items()}}


def write_report(questions: list[dict], configs: dict, spanish: dict) -> None:
    """
    Escribe results/results_en.md y results/results_en.json, junto a los resultados de las
    preguntas en español de las mismas fuentes.
    """
    ids = [q["id"] for q in questions]
    by_type = {t: [q["id"] for q in questions if q["type"] == t] for t in ("exacta", "conceptual")}
    lines = [
        "# Resultados del benchmark de recuperación en inglés",
        "",
        f"{len(questions)} preguntas en inglés ({len(by_type['exacta'])} exactas y "
        f"{len(by_type['conceptual'])} conceptuales) sobre la Wikipedia en inglés del sistema "
        "solar y de la Unión Europea, con multilingual-e5-small. "
        f"Se recuperan {N_CONTEXT_CHUNKS} fragmentos por pregunta. "
        "Entre corchetes, el intervalo de confianza del 95 %.",
        "",
        "| Configuración | Recall@1 | Recall@5 | Recall@20 | MRR | Recall@5 exactas "
        "| Recall@5 conceptuales |",
        "|---|---|---|---|---|---|---|",
    ]
    summary = {}
    for name, config in configs.items():
        results = config["per_question"]
        a = ev.metrics(results, ids)
        exact, conceptual = (ev.metrics(results, by_type[t]) for t in ("exacta", "conceptual"))
        summary[name] = {"all": a, "exacta": exact, "conceptual": conceptual}
        low, high = a["recall@5_ci"]
        lines.append(
            f"| {name} | {a['recall@1']:.0%} | **{a['recall@5']:.0%}** [{low:.0%}–{high:.0%}] | "
            f"{a['recall@20']:.0%} | {a['mrr']:.2f} | {exact['recall@5']:.0%} | "
            f"{conceptual['recall@5']:.0%} |"
        )
    lines += [
        "",
        "## Comparación con las mismas fuentes en español",
        "",
        f"{spanish['count']} preguntas en español sobre la Wikipedia en español del sistema "
        "solar y de la Unión "
        "Europea, del benchmark en español.",
        "",
        "| Configuración | Recall@5 inglés | Recall@5 español | Recall@20 inglés "
        "| Recall@20 español |",
        "|---|---|---|---|---|",
    ]
    for name, es in spanish["configs"].items():
        en = summary[name]["all"]
        lines.append(
            f"| {name} | {en['recall@5']:.0%} | {es['recall@5']:.0%} | "
            f"{en['recall@20']:.0%} | {es['recall@20']:.0%} |"
        )
    lines += [
        "",
        "## Preguntas sin la evidencia entre los 5 primeros fragmentos "
        "(búsqueda híbrida de la aplicación)",
        "",
    ]
    app_results = configs["Híbrida (stemmer en español)"]["per_question"]
    for q in questions:
        if app_results[q["id"]]["success_5"] == 0:
            lines.append(f"- {q['id']}: {q['question']}")
    (ev.RESULTS_DIR / "results_en.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (ev.RESULTS_DIR / "results_en.json").write_text(
        json.dumps(
            {"summary": summary, "configs": configs, "spanish": spanish},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


def main() -> None:
    """Comprueba las evidencias (``--check``) o hace la evaluación y escribe el informe."""
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--check", action="store_true", help="solo comprueba que las evidencias están en el corpus"
    )
    args = parser.parse_args()

    questions, corpus = load_questions(), load_corpus()
    if args.check:
        sys.exit(0 if ev.check_evidence(questions, ev.chunk_corpus(corpus)) else 1)

    configs = evaluate(questions, corpus)
    write_report(questions, configs, spanish_baseline())
    print((ev.RESULTS_DIR / "results_en.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
