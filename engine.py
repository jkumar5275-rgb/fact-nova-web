"""Gemini AI fact-checking engine with automatic offline demo fallback."""

from __future__ import annotations

import json
import os
import re
from typing import Any

# Try modern google-genai first, then legacy google-generativeai, then offline fallback
_CLIENT = None
_LEGACY_GENAI = None
_SDK_MODE = "offline"

_GEMINI_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

if _GEMINI_KEY:
    try:
        from google import genai  # type: ignore
        _CLIENT = genai.Client(api_key=_GEMINI_KEY)
        _SDK_MODE = "google-genai"
    except Exception:
        try:
            import google.generativeai as genai_legacy  # type: ignore
            genai_legacy.configure(api_key=_GEMINI_KEY)
            _LEGACY_GENAI = genai_legacy
            _SDK_MODE = "google-generativeai"
        except Exception:
            _SDK_MODE = "offline"


def engine_status_label() -> str:
    """Return human-readable engine status for header/menu display."""
    if _SDK_MODE == "google-genai":
        return "Gemini AI (google-genai)"
    if _SDK_MODE == "google-generativeai":
        return "Gemini AI (legacy SDK)"
    return "Offline Demo Mode"


def is_live_ai() -> bool:
    """Return True when connected to a Gemini SDK with an API key."""
    return _SDK_MODE in ("google-genai", "google-generativeai")


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    """Extract and parse a JSON object even if wrapped in markdown fences."""
    if not raw_text:
        return None
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)

    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass

    match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
    if match:
        try:
            parsed = json.loads(match.group(0))
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def _normalize_verdict(val: Any) -> str:
    s = str(val or "UNVERIFIED").strip().upper()
    if "FALSE" in s or "HOAX" in s or "FAKE" in s:
        return "FALSE"
    if "TRUE" in s and "PART" not in s and "MOSTLY" not in s:
        return "TRUE"
    if "PART" in s or "MIXED" in s or "HALF" in s or "MOSTLY" in s:
        return "PARTLY"
    return "UNVERIFIED"


def _call_gemini_json(prompt: str) -> dict[str, Any] | None:
    """Call Gemini SDK and return a parsed JSON dictionary."""
    if not is_live_ai():
        return None

    models_to_try = ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"]

    if _SDK_MODE == "google-genai" and _CLIENT is not None:
        for model_name in models_to_try:
            try:
                resp = _CLIENT.models.generate_content(
                    model=model_name,
                    contents=prompt,
                )
                text = getattr(resp, "text", "") or ""
                data = _extract_json_object(text)
                if data:
                    return data
            except Exception:
                continue

    if _SDK_MODE == "google-generativeai" and _LEGACY_GENAI is not None:
        for model_name in models_to_try:
            try:
                model = _LEGACY_GENAI.GenerativeModel(model_name)
                resp = model.generate_content(prompt)
                text = getattr(resp, "text", "") or ""
                data = _extract_json_object(text)
                if data:
                    return data
            except Exception:
                continue

    return None


def _offline_fact_check(claim: str) -> dict[str, Any]:
    """Deterministic local heuristic fallback when offline or no API key is set."""
    c_low = claim.lower()
    absolutes = ["100%", "always", "never", "cures all", "guaranteed", "miracle", "proven cure", "everyone"]
    sensational = ["shocking", "exposed", "forward to", "urgent", "secret", "banned", "free money"]

    abs_hits = [w for w in absolutes if w in c_low]
    sen_hits = [w for w in sensational if w in c_low]

    score = 55
    verdict = "UNVERIFIED"
    evidence_score = 35

    if any(k in c_low for k in ["cures all", "flat earth", "drink bleach", "free cash for all"]):
        verdict = "FALSE"
        score = 84
        evidence_score = 18
    elif abs_hits or sen_hits:
        verdict = "PARTLY"
        score = 62
        evidence_score = 40
    else:
        verdict = "UNVERIFIED"
        score = 52
        evidence_score = 45

    bias_bits = []
    if abs_hits:
        bias_bits.append(f"Uses absolute terms ({', '.join(abs_hits)}).")
    if sen_hits:
        bias_bits.append(f"Uses high-emotion/viral hooks ({', '.join(sen_hits)}).")
    if not bias_bits:
        bias_bits.append("Check primary official records, dates, and independent reporting.")

    return {
        "verdict": verdict,
        "confidence": score,
        "evidence_score": evidence_score,
        "reasoning": (
            f"[Offline Demo Mode] Local check evaluated the claim structure without live web/AI search. "
            f"Claims with absolute guarantees or urgent forwards require cross-checking against authoritative sources."
        ),
        "sources": [
            "Official government / regulatory advisories",
            "Peer-reviewed scientific or statistical publications",
            "Multiple independent reputable news outlets",
        ],
        "bias_notes": " ".join(bias_bits),
        "key_entities": ["Claim subject", "Timeframe / location"],
    }


def analyze_claim(claim: str) -> dict[str, Any]:
    """Analyze a claim using Gemini AI if configured, else offline fallback."""
    cleaned = " ".join(claim.strip().split())
    prompt = f"""You are FACT NOVA, a careful, neutral fact-checking assistant.
Analyze the following claim and return ONLY valid JSON (no markdown, no extra text) with these exact keys:
{{
  "verdict": "TRUE" | "FALSE" | "PARTLY" | "UNVERIFIED",
  "confidence": <integer 0 to 100>,
  "evidence_score": <integer 0 to 100>,
  "reasoning": "<concise 2-4 sentence explanation of why and what evidence matters>",
  "sources": ["<source type or authority 1>", "<source type or authority 2>", "<source type or authority 3>"],
  "bias_notes": "<brief note on loaded language, missing context, or framing bias>",
  "key_entities": ["<entity/topic 1>", "<entity/topic 2>"]
}}

Claim to check:
\"\"\"{cleaned}\"\"\""""

    ai_data = _call_gemini_json(prompt)
    if not ai_data:
        return _offline_fact_check(cleaned)

    verdict = _normalize_verdict(ai_data.get("verdict"))
    try:
        confidence = max(0, min(100, int(ai_data.get("confidence", 60))))
    except Exception:
        confidence = 60

    try:
        evidence_score = max(0, min(100, int(ai_data.get("evidence_score", 50))))
    except Exception:
        evidence_score = 50

    sources = ai_data.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = ["Primary official records", "Independent corroborated reporting"]
    else:
        sources = [str(s) for s in sources[:5]]

    entities = ai_data.get("key_entities")
    if not isinstance(entities, list):
        entities = []
    else:
        entities = [str(e) for e in entities[:6]]

    return {
        "verdict": verdict,
        "confidence": confidence,
        "evidence_score": evidence_score,
        "reasoning": str(ai_data.get("reasoning") or "No detailed reasoning returned.").strip(),
        "sources": sources,
        "bias_notes": str(ai_data.get("bias_notes") or "No obvious framing bias noted.").strip(),
        "key_entities": entities,
    }


def compare_two_claims(claim_a: str, claim_b: str) -> dict[str, Any]:
    """Compare two claims side by side."""
    a_res = analyze_claim(claim_a)
    b_res = analyze_claim(claim_b)

    prompt = f"""Compare these two claims briefly and neutrally. Return ONLY valid JSON:
{{
  "comparison_summary": "<2-3 sentence comparison of accuracy, nuance, and evidence>",
  "stronger_claim": "Claim A" | "Claim B" | "Neither / Both Need Context"
}}

Claim A: {claim_a}
Claim B: {claim_b}"""

    ai_cmp = _call_gemini_json(prompt)
    if ai_cmp:
        summary = str(ai_cmp.get("comparison_summary") or "").strip()
        stronger = str(ai_cmp.get("stronger_claim") or "Neither / Both Need Context").strip()
    else:
        summary = (
            f"[Offline Demo Mode] Claim A is rated {a_res['verdict']} ({a_res['confidence']}% confidence) "
            f"and Claim B is rated {b_res['verdict']} ({b_res['confidence']}% confidence). "
            f"Compare specific dates, numbers, and primary sources for both."
        )
        stronger = "Neither / Both Need Context"

    return {
        "claim_a": claim_a,
        "result_a": a_res,
        "claim_b": claim_b,
        "result_b": b_res,
        "comparison_summary": summary,
        "stronger_claim": stronger,
    }


def generate_quiz_questions(topic: str = "fact-checking and media literacy", count: int = 3) -> list[dict[str, Any]]:
    """Generate multiple-choice fact-checking quiz questions."""
    prompt = f"""Create {count} multiple-choice questions on "{topic}" to help users spot misinformation, bias, and weak evidence.
Return ONLY valid JSON with this structure:
{{
  "questions": [
    {{
      "question": "<question text>",
      "options": ["A) ...", "B) ...", "C) ...", "D) ..."],
      "answer": "A",
      "explanation": "<brief explanation>"
    }}
  ]
}}"""

    ai_q = _call_gemini_json(prompt)
    if ai_q and isinstance(ai_q.get("questions"), list) and ai_q["questions"]:
        valid: list[dict[str, Any]] = []
        for q in ai_q["questions"][:count]:
            if isinstance(q, dict) and q.get("question") and isinstance(q.get("options"), list) and len(q["options"]) >= 2:
                ans = str(q.get("answer", "A")).strip().upper()[:1]
                if ans not in ("A", "B", "C", "D"):
                    ans = "A"
                valid.append({
                    "question": str(q["question"]),
                    "options": [str(o) for o in q["options"][:4]],
                    "answer": ans,
                    "explanation": str(q.get("explanation") or "Check primary sources and context."),
                })
        if valid:
            return valid

    return [
        {
            "question": "A viral message claims a single common drink '100% cures' a serious illness overnight. What is the best first step?",
            "options": [
                "A) Forward it immediately so friends see it first",
                "B) Treat absolute miracle-cure claims with skepticism and check medical/public health sources",
                "C) Assume it is true because many people shared it",
                "D) Replace prescribed care without asking a professional",
            ],
            "answer": "B",
            "explanation": "Sensational, absolute cure claims without peer-reviewed evidence or official health guidance are a classic red flag.",
        },
        {
            "question": "An dramatic video clip is shared during today's news cycle. What context check matters most?",
            "options": [
                "A) Check when and where the footage was originally filmed and whether it matches today's event",
                "B) Count how many likes the post has",
                "C) Judge based only on the most emotional caption",
                "D) Ignore dates because older clips are identical to new ones",
            ],
            "answer": "A",
            "explanation": "Out-of-context older footage frequently circulates as breaking news; verifying date, location, and original source prevents false attribution.",
        },
        {
            "question": "Which statement shows stronger evidence than an anonymous social media post?",
            "options": [
                "A) An unverified screenshot with cropped timestamps",
                "B) A named primary report, dataset, or official record with clear methodology and date",
                "C) A rumor repeated across three chat groups",
                "D) A headline using 'SHOCKING!' and all caps",
            ],
            "answer": "B",
            "explanation": "Traceable primary sources, clear dates, and verifiable methods provide much stronger evidence than anonymous forwards.",
        },
    ]