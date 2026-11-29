"""Benchmark de la recuperación del RAG: modelos de embeddings y tipos de búsqueda.

Para cada pregunta se recuperan los fragmentos igual que en la aplicación y se busca
la posición del primero que contiene la evidencia de la respuesta. Con eso se calcula:

- Recall@k: proporción de preguntas cuya evidencia está entre los k primeros fragmentos
  (``success@k`` de trec_eval). Recall@20 es lo que realmente llega al LLM (N_CONTEXT_CHUNKS).
- MRR: media de 1/posición del primer fragmento con la evidencia (``recip_rank``).

Las métricas las calcula pytrec_eval, la implementación en Python de trec_eval, a partir
de los juicios de relevancia (qrels: qué fragmentos contienen la evidencia de cada pregunta)
y de los resultados de cada configuración. El intervalo de confianza se calcula con
el bootstrap de SciPy.
"""

import argparse
import json
import re
import sys
import time
import unicodedata
from pathlib import Path
from typing import Callable

import chromadb
import numpy as np
import pytrec_eval
from scipy import stats

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from app.repositories.ChunkRepository import ChunkRepository  # noqa: E402
from app.services.EmbeddingsService import EmbeddingsService  # noqa: E402
from app.services.KeywordSearchService import KeywordSearchService  # noqa: E402
from app.services.RagService import N_CONTEXT_CHUNKS, RagService  # noqa: E402
from app.utils.text import split_into_chunks  # noqa: E402

HERE = Path(__file__).resolve().parent
RESULTS_DIR = HERE / "results"
OWNER = "benchmark"

MODELS = {
    "MiniLM-L6 (anterior, inglés)": "all-MiniLM-L6-v2",
    "paraphrase-multilingual-MiniLM-L12": (
        "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    ),
    "multilingual-e5-small (actual)": "intfloat/multilingual-e5-small",
}
K_VALUES = (1, 5, 20)
MEASURES = {"success.1,5,20", "recip_rank"}
BOOTSTRAP_ITERATIONS = 2000


def normalize(text: str) -> str:
    """Quita las citas de Wikipedia y las marcas de Markdown y pasa el texto a minúsculas."""
    text = re.sub(r"\[\d+\]", "", text)
    text = re.sub(r"[*`|#«»“”\"]", "", text)
    return " ".join(text.lower().split())


def normalize_aggressive(text: str) -> str:
    """
    Normalización agresiva, solo para comprobar la robustez de los resultados: además
    quita tildes y toda la puntuación, así que "4.568" y "4568" se consideran iguales.
    """
    text = unicodedata.normalize("NFKD", normalize(text))
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"[^\w\s]|_", "", text)
    return " ".join(text.split())


def load_corpus() -> dict[str, list[dict]]:
    """Carga las páginas de cada fuente del corpus, por nombre de fuente."""
    return {
        path.stem: json.loads(path.read_text(encoding="utf-8"))["pages"]
        for path in sorted((HERE / "corpus").glob("*.json"))
    }


def load_questions() -> list[dict]:
    """Carga las preguntas del banco de pruebas, con su evidencia y su respuesta de referencia."""
    return json.loads((HERE / "questions.json").read_text(encoding="utf-8"))


def chunk_corpus(corpus: dict[str, list[dict]]) -> dict[str, list[tuple[str, dict]]]:
    """Trocea cada fuente en fragmentos igual que la ingesta de la aplicación."""
    return {
        source: [
            (chunk, {"source": page["url"], "title": page.get("title")})
            for page in pages
            for chunk in split_into_chunks(page["content"])
        ]
        for source, pages in corpus.items()
    }


def check_evidence(questions: list[dict], chunks: dict[str, list[tuple[str, dict]]]) -> bool:
    """Comprueba que la evidencia de cada pregunta está entera dentro de algún fragmento."""
    ok = True
    for q in questions:
        texts = [normalize(text) for text, _ in chunks[q["source"]]]
        found = sum(any(normalize(e) in text for e in q["evidence"]) for text in texts)
        if not found:
            ok = False
            print(f"  FALTA  {q['id']}: {q['evidence']}")
        elif found > 3:
            print(
                f"  AVISO  {q['id']}: la evidencia aparece en {found} fragmentos; "
                "quizá es poco específica"
            )
    print(
        "Todas las evidencias están en el corpus."
        if ok
        else "Hay evidencias que no se encuentran."
    )
    return ok


def truncation(embeddings: EmbeddingsService, chunks: list[str]) -> dict:
    """
    Cuenta cuántos fragmentos superan los tokens que lee el modelo, que ignora el resto del
    texto.
    """
    model = embeddings.model
    limit = model.max_seq_length
    lengths = [len(model.tokenizer(chunk)["input_ids"]) for chunk in chunks]
    return {
        "max_tokens": limit,
        "median_tokens": sorted(lengths)[len(lengths) // 2],
        "truncated": sum(n > limit for n in lengths) / len(lengths),
    }


def bootstrap_ci(values: list[float]) -> tuple[float, float]:
    """Calcula el intervalo de confianza del 95 % de la media, remuestreando las preguntas."""
    result = stats.bootstrap((np.array(values),), np.mean, n_resamples=BOOTSTRAP_ITERATIONS,
                             method="percentile", random_state=0)
    return float(result.confidence_interval.low), float(result.confidence_interval.high)


def qrels_for(questions: list[dict], store: ChunkRepository, roots: dict[str, int],
              normalizer: Callable[[str], str] = normalize) -> dict:
    """
    Devuelve los juicios de relevancia en el formato de trec_eval, es decir, los fragmentos de
    la fuente de cada pregunta que contienen alguna de sus evidencias.
    """
    chunks = {source: store.get_all(OWNER, root) for source, root in roots.items()}
    qrels = {}
    for q in questions:
        wanted = [normalizer(e) for e in q["evidence"]]
        qrels[q["id"]] = {
            chunk.id: 1
            for chunk in chunks[q["source"]]
            if any(w in normalizer(chunk.text) for w in wanted)
        }
    return qrels


def run_config(
    questions: list[dict], roots: dict[str, int], retrieve: Callable[[str, int], list]
) -> dict:
    """
    Ejecuta una configuración y devuelve sus resultados en el formato de trec_eval y su
    latencia.
    """
    run, latencies = {}, []
    for q in questions:
        start = time.perf_counter()
        chunks = retrieve(q["question"], roots[q["source"]])
        latencies.append((time.perf_counter() - start) * 1000)
        # trec_eval ordena por puntuación, así que el primer fragmento recibe la más alta
        run[q["id"]] = {
            chunk.id: float(len(chunks) - position) for position, chunk in enumerate(chunks)
        }
    return {"run": run, "latency_ms": float(np.median(latencies))}


def per_question(qrels: dict, run: dict) -> dict:
    """Calcula las métricas de cada pregunta con pytrec_eval."""
    return pytrec_eval.RelevanceEvaluator(qrels, MEASURES).evaluate(run)


def metrics(results: dict, ids: list[str]) -> dict:
    """
    Calcula la media de las métricas de las preguntas indicadas, con el intervalo de confianza
    del Recall@5.
    """
    values = {f"recall@{k}": [results[i][f"success_{k}"] for i in ids] for k in K_VALUES}
    values["mrr"] = [results[i]["recip_rank"] for i in ids]
    summary = {name: float(np.mean(v)) for name, v in values.items()}
    summary["recall@5_ci"] = bootstrap_ci(values["recall@5"])
    return summary


def evaluate(questions: list[dict], corpus: dict[str, list[dict]]) -> dict:
    """
    Mide cada configuración (modelo y tipo de búsqueda) sobre todas las preguntas.

    Devuelve las métricas de cada pregunta y configuración y el recorte de los fragmentos de
    cada modelo.
    """
    roots = {source: index for index, source in enumerate(corpus, start=1)}
    configs: dict[str, dict] = {}
    truncations: dict[str, dict] = {}
    chunks = None

    for label, model_name in MODELS.items():
        print(f"Modelo {label}: cargando y vectorizando el corpus...", flush=True)
        embeddings = EmbeddingsService(model_name)
        if chunks is None:
            # Los fragmentos son los mismos con todos los modelos, así que se crean una sola vez
            chunks = chunk_corpus(corpus)
        all_texts = [text for source_chunks in chunks.values() for text, _ in source_chunks]
        truncations[label] = truncation(embeddings, all_texts)

        store = ChunkRepository(
            chromadb.EphemeralClient(), collection_name=f"bench_{len(configs)}"
        )
        for source, source_chunks in chunks.items():
            texts = [text for text, _ in source_chunks]
            store.add(
                texts,
                embeddings.embed_documents(texts),
                [m for _, m in source_chunks],
                OWNER,
                roots[source],
                False,
            )

        qrels = qrels_for(questions, store, roots)
        qrels_aggressive = qrels_for(questions, store, roots, normalize_aggressive)

        keyword_search = KeywordSearchService(store)
        # El índice BM25 se construye antes de medir, para que no cuente en la latencia
        for root in roots.values():
            keyword_search.search("calentar índice", OWNER, root, 1)

        vector = RagService(store, embeddings)
        hybrid = RagService(store, embeddings, keyword_search)
        # Cada configuración es una función que recibe la pregunta y la fuente y devuelve los
        # fragmentos
        runs = {
            f"Vectorial · {label}": lambda question, root: vector.retrieve_chunks(
                question, OWNER, root
            ),
            f"Híbrida · {label}": lambda question, root: hybrid.retrieve_chunks(
                question, OWNER, root
            ),
        }
        if "BM25" not in configs:
            # BM25 no depende del modelo de embeddings, así que se mide una sola vez
            runs["BM25"] = lambda question, root: keyword_search.search(
                question, OWNER, root, N_CONTEXT_CHUNKS
            )
        for name, retrieve in runs.items():
            result = run_config(questions, roots, retrieve)
            configs[name] = {
                "per_question": per_question(qrels, result["run"]),
                "per_question_aggressive": per_question(qrels_aggressive, result["run"]),
                "latency_ms": result["latency_ms"],
            }

    return {"configs": configs, "truncation": truncations}


CONFIG_ORDER = [
    "Vectorial · MiniLM-L6 (anterior, inglés)",
    "Vectorial · paraphrase-multilingual-MiniLM-L12",
    "Vectorial · multilingual-e5-small (actual)",
    "BM25",
    "Híbrida · MiniLM-L6 (anterior, inglés)",
    "Híbrida · paraphrase-multilingual-MiniLM-L12",
    "Híbrida · multilingual-e5-small (actual)",
]


def summarize(questions: list[dict], raw: dict) -> dict:
    """Resume las métricas de cada configuración, en total y por tipo de pregunta."""
    types = sorted({q["type"] for q in questions})
    summary = {}
    for name in CONFIG_ORDER:
        results = raw["configs"][name]["per_question"]
        entry = {
            "all": metrics(results, [q["id"] for q in questions]),
            "latency_ms": raw["configs"][name]["latency_ms"],
        }
        for question_type in types:
            entry[question_type] = metrics(
                results, [q["id"] for q in questions if q["type"] == question_type]
            )
        summary[name] = entry
    return summary


def write_report(questions: list[dict], summary: dict, raw: dict) -> None:
    """Escribe results/results.md y results/results.json."""
    RESULTS_DIR.mkdir(exist_ok=True)
    counts = {t: sum(q["type"] == t for q in questions) for t in ("exacta", "conceptual")}
    lines = [
        "# Resultados del benchmark de recuperación",
        "",
        f"{len(questions)} preguntas ({counts['exacta']} exactas y "
        f"{counts['conceptual']} conceptuales) sobre "
        f"{len({q['source'] for q in questions})} fuentes. "
        f"Se recuperan {N_CONTEXT_CHUNKS} fragmentos por pregunta, "
        "como en la aplicación. Entre corchetes, el intervalo de confianza del 95 %.",
        "",
        "| Configuración | Recall@1 | Recall@5 | Recall@20 | MRR | Recall@5 exactas "
        "| Recall@5 conceptuales | Latencia (mediana) |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, entry in summary.items():
        a = entry["all"]
        low, high = a["recall@5_ci"]
        lines.append(
            f"| {name} | {a['recall@1']:.0%} | **{a['recall@5']:.0%}** [{low:.0%}–{high:.0%}] | "
            f"{a['recall@20']:.0%} | {a['mrr']:.2f} | {entry['exacta']['recall@5']:.0%} | "
            f"{entry['conceptual']['recall@5']:.0%} | "
            f"{entry['latency_ms']:.0f} ms |"
        )
    lines += [
        "",
        "## Fragmentos más largos de lo que lee cada modelo",
        "",
        "| Modelo | Tokens que lee | Mediana de tokens por fragmento | Fragmentos recortados |",
        "|---|---|---|---|",
    ]
    for label, t in raw["truncation"].items():
        lines.append(
            f"| {label} | {t['max_tokens']} | {t['median_tokens']} | {t['truncated']:.0%} |"
        )
    lines += [
        "",
        "## Robustez de la comparación",
        "",
        "Los mismos fragmentos recuperados, comparados con la evidencia de dos formas: la normal "
        "(sin Markdown ni citas, en minúsculas) y una agresiva que además quita tildes "
        "y puntuación "
        "(\"4.568\" = \"4568\"). Si los resultados apenas cambian, los fallos medidos son de la "
        "búsqueda y no de cómo se compara el texto.",
        "",
        "| Configuración | Recall@5 normal | Recall@5 agresiva | Recall@20 normal "
        "| Recall@20 agresiva | Preguntas que cambian |",
        "|---|---|---|---|---|---|",
    ]
    ids = [q["id"] for q in questions]
    for name in CONFIG_ORDER:
        config = raw["configs"][name]
        normal = metrics(config["per_question"], ids)
        aggressive = metrics(config["per_question_aggressive"], ids)
        changes = [
            i for i in ids if config["per_question"][i] != config["per_question_aggressive"][i]
        ]
        lines.append(
            f"| {name} | {normal['recall@5']:.0%} | {aggressive['recall@5']:.0%} | "
            f"{normal['recall@20']:.0%} | {aggressive['recall@20']:.0%} | {len(changes)} |"
        )
        if changes:
            lines.append(f"|  ↳ preguntas que cambian: {', '.join(changes)} | | | | | |")
    lines += [
        "",
        "## Preguntas que ninguna configuración encuentra entre los 20 primeros fragmentos",
        "",
    ]
    for q in questions:
        if all(
            raw["configs"][name]["per_question"][q["id"]]["success_20"] == 0
            for name in CONFIG_ORDER
        ):
            lines.append(f"- {q['id']}: {q['question']}")
    (RESULTS_DIR / "results.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (RESULTS_DIR / "results.json").write_text(
        json.dumps(
            {"summary": summary, "raw": raw, "questions": [q["id"] for q in questions]},
            ensure_ascii=False,
            indent=1,
        ),
        encoding="utf-8",
    )


def plot(summary: dict) -> None:
    """Dibuja el Recall@5 de cada configuración, por tipo de pregunta (PNG para la memoria)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    surface, ink, secondary, muted, grid = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9"
    series = [
        ("exacta", "Preguntas exactas", "#2a78d6"),
        ("conceptual", "Preguntas conceptuales", "#eb6834"),
    ]
    names = list(summary)
    bar, gap = 0.34, 0.03

    fig, ax = plt.subplots(figsize=(9, 5.2), facecolor=surface)
    ax.set_facecolor(surface)
    for offset, (key, label, color) in zip((-1, 1), series):
        positions = [i + offset * (bar / 2 + gap / 2) for i in range(len(names))]
        values = [summary[name][key]["recall@5"] * 100 for name in names]
        ax.barh(positions, values, height=bar, color=color, label=label, zorder=2)
        for y, value in zip(positions, values):
            ax.text(value + 1, y, f"{value:.0f} %", va="center", fontsize=8.5, color=secondary)

    ax.set_yticks(range(len(names)), names, fontsize=9, color=ink)
    ax.invert_yaxis()
    ax.set_xlim(0, 108)
    ax.set_xticks(
        range(0, 101, 20), [f"{v} %" for v in range(0, 101, 20)], fontsize=8.5, color=muted
    )
    ax.grid(axis="x", color=grid, linewidth=1, zorder=0)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(grid)
    ax.tick_params(length=0)
    ax.set_title(
        "Recall@5: la respuesta está entre los 5 primeros fragmentos",
        loc="left",
        fontsize=11,
        color=ink,
        pad=28,
    )
    ax.legend(
        loc="lower left",
        bbox_to_anchor=(0, 1.0),
        ncol=2,
        frameon=False,
        fontsize=9,
        labelcolor=secondary,
    )
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "recall_por_tipo.png", dpi=200, facecolor=surface)


def main() -> None:
    """
    Comprueba las evidencias (``--check``) o hace la evaluación completa y escribe el informe.
    """
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--check", action="store_true", help="solo comprueba que las evidencias están en el corpus"
    )
    args = parser.parse_args()

    questions, corpus = load_questions(), load_corpus()
    if args.check:
        sys.exit(0 if check_evidence(questions, chunk_corpus(corpus)) else 1)

    raw = evaluate(questions, corpus)
    summary = summarize(questions, raw)
    write_report(questions, summary, raw)
    plot(summary)
    print((RESULTS_DIR / "results.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    main()
