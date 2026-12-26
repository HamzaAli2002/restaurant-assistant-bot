"""Gemini helpers: retry, JSON calls, embeddings, persona answers."""
import json
import re
import time

import numpy as np
from google.genai import types

from app import config
from app.persona import SYSTEM_PROMPT


def with_retry(fn, tries=2):
    for i in range(tries):
        try:
            return fn()
        except Exception as e:
            print(f"[gemini error, try {i + 1}/{tries}] {str(e)[:300]}", flush=True)
            if i == tries - 1 or ("429" not in str(e) and "503" not in str(e)):
                raise
            time.sleep(5)


def parse_json(text: str) -> dict:
    text = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    return json.loads(text)


def json_call(prompt: str) -> dict:
    """Ek prompt -> parsed JSON (intent / planner calls)."""
    r = with_retry(lambda: config.gen.models.generate_content(
        model=config.CHAT_MODEL, contents=prompt,
        config=types.GenerateContentConfig(temperature=0, response_mime_type="application/json")), tries=1)
    return parse_json(r.text)


def embed_query(text: str) -> list[float]:
    res = with_retry(lambda: config.gen.models.embed_content(
        model=config.EMBED_MODEL, contents=text,
        config=types.EmbedContentConfig(task_type="RETRIEVAL_QUERY", output_dimensionality=config.DIMS)))
    v = np.array(res.embeddings[0].values, dtype=float)
    return (v / np.linalg.norm(v)).tolist()


def answer_llm(hist, state, q, block_title, block):
    """Persona + rules ke saath jawab (history + CONTEXT/TOOL RESULT block)."""
    contents = [types.Content(role=m["role"], parts=[types.Part(text=m["text"])]) for m in hist]
    contents.append(types.Content(role="user", parts=[types.Part(text=(
        f"{block_title}:\n{block}\n\nCUSTOMER STATE: {json.dumps(state, ensure_ascii=False)}\n\nCUSTOMER MESSAGE: {q}"))]))
    r = with_retry(lambda: config.gen.models.generate_content(
        model=config.CHAT_MODEL, contents=contents,
        config=types.GenerateContentConfig(system_instruction=SYSTEM_PROMPT, temperature=0.3)))
    return (r.text or "").strip() or "Sorry, I couldn't generate an answer. Please try again."
