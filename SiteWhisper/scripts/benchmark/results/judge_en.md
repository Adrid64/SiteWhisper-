# Evaluación de las respuestas con un LLM como juez

12 preguntas. Respuestas generadas con gemini-2.5-flash (búsqueda híbrida, multilingual-e5-small) y juzgadas por openai/gpt-oss-120b frente a la respuesta de referencia. Puntuación de 1 a 5; entre corchetes, el intervalo de confianza del 95 % de la media.

| Criterio | Todas | Exactas | Conceptuales | Puntuación ≥ 4 |
|---|---|---|---|---|
| Grounding | 4.92 [4.75–5.00] | 5.00 [5.00–5.00] | 4.83 [4.50–5.00] | 100% |
| Faithfulness | 4.92 [4.75–5.00] | 5.00 [5.00–5.00] | 4.83 [4.50–5.00] | 100% |
| Completeness | 4.67 [4.17–5.00] | 4.83 [4.50–5.00] | 4.50 [3.50–5.00] | 92% |
| Nuggets | 4.75 [4.25–5.00] | 5.00 [5.00–5.00] | 4.50 [3.50–5.00] | 92% |

Preguntas con algún criterio puntuado con 2 o menos:

- en-ss-03 · Where does the Sun's influence end? — Completeness 2: No menciona directamente la heliopausa a ~70‑90 UA como respuesta principal, y aporta datos adicionales que no son esenciales para la pregunta.; Nuggets 2: Falta el hecho clave de la referencia (heliopausa alrededor de 70‑90 UA); se dan otros datos pero no el nugget central.
