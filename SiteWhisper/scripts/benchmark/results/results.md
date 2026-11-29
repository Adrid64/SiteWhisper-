# Resultados del benchmark de recuperación

61 preguntas (27 exactas y 34 conceptuales) sobre 5 fuentes. Se recuperan 20 fragmentos por pregunta, como en la aplicación. Entre corchetes, el intervalo de confianza del 95 %.

| Configuración | Recall@1 | Recall@5 | Recall@20 | MRR | Recall@5 exactas | Recall@5 conceptuales | Latencia (mediana) |
|---|---|---|---|---|---|---|---|
| Vectorial · MiniLM-L6 (anterior, inglés) | 10% | **33%** [21%–44%] | 62% | 0.22 | 41% | 26% | 11 ms |
| Vectorial · paraphrase-multilingual-MiniLM-L12 | 23% | **51%** [39%–62%] | 74% | 0.35 | 48% | 53% | 18 ms |
| Vectorial · multilingual-e5-small (actual) | 36% | **75%** [64%–85%] | 90% | 0.53 | 85% | 68% | 18 ms |
| BM25 | 33% | **69%** [57%–80%] | 93% | 0.49 | 78% | 62% | 2 ms |
| Híbrida · MiniLM-L6 (anterior, inglés) | 25% | **56%** [43%–67%] | 89% | 0.41 | 59% | 53% | 14 ms |
| Híbrida · paraphrase-multilingual-MiniLM-L12 | 21% | **66%** [54%–77%] | 93% | 0.44 | 67% | 65% | 21 ms |
| Híbrida · multilingual-e5-small (actual) | 44% | **82%** [72%–90%] | 95% | 0.60 | 85% | 79% | 22 ms |

## Fragmentos más largos de lo que lee cada modelo

| Modelo | Tokens que lee | Mediana de tokens por fragmento | Fragmentos recortados |
|---|---|---|---|
| MiniLM-L6 (anterior, inglés) | 256 | 305 | 88% |
| paraphrase-multilingual-MiniLM-L12 | 128 | 222 | 97% |
| multilingual-e5-small (actual) | 512 | 222 | 0% |

## Robustez de la comparación

Los mismos fragmentos recuperados, comparados con la evidencia de dos formas: la normal (sin Markdown ni citas, en minúsculas) y una agresiva que además quita tildes y puntuación ("4.568" = "4568"). Si los resultados apenas cambian, los fallos medidos son de la búsqueda y no de cómo se compara el texto.

| Configuración | Recall@5 normal | Recall@5 agresiva | Recall@20 normal | Recall@20 agresiva | Preguntas que cambian |
|---|---|---|---|---|---|
| Vectorial · MiniLM-L6 (anterior, inglés) | 33% | 33% | 62% | 62% | 0 |
| Vectorial · paraphrase-multilingual-MiniLM-L12 | 51% | 51% | 74% | 74% | 0 |
| Vectorial · multilingual-e5-small (actual) | 75% | 75% | 90% | 90% | 0 |
| BM25 | 69% | 69% | 93% | 93% | 0 |
| Híbrida · MiniLM-L6 (anterior, inglés) | 56% | 56% | 89% | 89% | 0 |
| Híbrida · paraphrase-multilingual-MiniLM-L12 | 66% | 66% | 93% | 93% | 0 |
| Híbrida · multilingual-e5-small (actual) | 82% | 82% | 95% | 95% | 0 |

## Preguntas que ninguna configuración encuentra entre los 20 primeros fragmentos

