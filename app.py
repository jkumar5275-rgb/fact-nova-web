"""Flask web server for FACT NOVA — Green Scrapbook Edition."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime
from typing import Any

from flask import Flask, Response, jsonify, render_template, request

import engine as _engine_mod
from storage import ScrapbookStorage

app = Flask(__name__)


def _build_storage():
    try:
        inst = ScrapbookStorage()
    except TypeError:
        inst = ScrapbookStorage("factnova_web_data.json")

    if not hasattr(inst, "data") or not isinstance(getattr(inst, "data"), dict):
        inst.data = {"history": [], "watchlist": [], "alerts": []}
    inst.data.setdefault("history", [])
    inst.data.setdefault("watchlist", [])
    inst.data.setdefault("alerts", [])

    if not hasattr(inst, "save") or not callable(getattr(inst, "save")):
        web_file = os.path.join(os.path.dirname(os.path.abspath(__file__)), "factnova_web_data.json")

        def _save_web_json():
            with open(web_file, "w", encoding="utf-8") as fh:
                json.dump(inst.data, fh, indent=2, ensure_ascii=False)

        inst.save = _save_web_json  # type: ignore[attr-defined]

    if not hasattr(inst, "add_history") or not callable(getattr(inst, "add_history")):
        def _add_history(entry: dict[str, Any]):
            inst.data["history"].insert(0, entry)
            inst.save()

        inst.add_history = _add_history  # type: ignore[attr-defined]

    if not hasattr(inst, "add_watchlist") or not callable(getattr(inst, "add_watchlist")):
        def _add_watchlist(item: dict[str, Any]):
            inst.data["watchlist"].insert(0, item)
            inst.save()

        inst.add_watchlist = _add_watchlist  # type: ignore[attr-defined]

    return inst


storage = _build_storage()


def _find_callable(*names: str):
    for name in names:
        fn = getattr(_engine_mod, name, None)
        if callable(fn):
            return fn
    return None


_CHECK_FN = _find_callable(
    "fact_check_claim",
    "check_claim",
    "verify_claim",
    "analyze_claim",
    "run_fact_check",
)
_COMPARE_FN = _find_callable(
    "compare_two_claims",
    "compare_claims",
    "side_by_side_compare",
)
_BIAS_FN = _find_callable(
    "analyze_bias_and_evidence",
    "analyze_bias",
    "check_bias_and_evidence",
    "decode_bias",
)
_STATUS_FN = _find_callable(
    "engine_status_label",
    "get_engine_status",
    "engine_mode_label",
)


def _get_engine_label() -> str:
    if callable(_STATUS_FN):
        try:
            return str(_STATUS_FN())
        except Exception:
            pass
    if os.environ.get("GEMINI_API_KEY"):
        return "Gemini AI (google-genai)"
    return "Offline / Fallback Mode"


def _gemini_raw_prompt(prompt: str) -> str | None:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        return None
    try:
        from google import genai  # type: ignore

        client = genai.Client(api_key=api_key)
        response = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=prompt,
        )
        return (getattr(response, "text", None) or "").strip() or None
    except Exception:
        return None


def _normalize_check_output(raw: Any, claim: str) -> dict[str, Any]:
    if isinstance(raw, dict):
        verdict = str(raw.get("verdict") or raw.get("status") or "UNVERIFIED").upper()
        try:
            score = int(raw.get("score", raw.get("evidence_score", 50)))
        except (TypeError, ValueError):
            score = 50
        score = max(0, min(100, score))
        summary = str(raw.get("summary") or raw.get("explanation") or raw.get("analysis") or "")
        evidence = raw.get("evidence") or raw.get("supporting_points") or []
        red_flags = raw.get("red_flags") or raw.get("flags") or []
        sources = raw.get("sources") or raw.get("recommended_sources") or []
        return {
            "verdict": verdict,
            "score": score,
            "summary": summary or f"Checked claim: {claim}",
            "evidence": evidence if isinstance(evidence, list) else [str(evidence)],
            "red_flags": red_flags if isinstance(red_flags, list) else [str(red_flags)],
            "sources": sources if isinstance(sources, list) else [str(sources)],
        }

    text = str(raw or "").strip()
    upper = text.upper()
    if "FALSE" in upper and "PARTLY" not in upper:
        verdict = "FALSE"
        score = 20
    elif "TRUE" in upper and "PARTLY" not in upper:
        verdict = "TRUE"
        score = 85
    elif "PARTLY" in upper or "MISLEADING" in upper or "MIXED" in upper:
        verdict = "PARTLY TRUE"
        score = 50
    else:
        verdict = "UNVERIFIED"
        score = 45

    return {
        "verdict": verdict,
        "score": score,
        "summary": text or "No explanation returned by engine.",
        "evidence": [],
        "red_flags": [],
        "sources": [],
    }


def _run_claim_verification(claim: str) -> dict[str, Any]:
    if callable(_CHECK_FN):
        try:
            return _normalize_check_output(_CHECK_FN(claim), claim)
        except TypeError:
            pass

    ai_text = _gemini_raw_prompt(
        "Fact-check the following claim concisely. Return valid JSON with keys: "
        'verdict ("TRUE", "FALSE", "PARTLY TRUE", or "UNVERIFIED"), '
        "score (integer 0 to 100), summary (string), evidence (list of strings), "
        "red_flags (list of strings), sources (list of strings).\n\n"
        f"Claim: {claim}"
    )
    if ai_text:
        cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", ai_text, flags=re.MULTILINE).strip()
        try:
            parsed = json.loads(cleaned)
            return _normalize_check_output(parsed, claim)
        except Exception:
            return _normalize_check_output(ai_text, claim)

    return {
        "verdict": "UNVERIFIED",
        "score": 50,
        "summary": (
            f"Recorded '{claim}' in your scrapbook. Set GEMINI_API_KEY in your environment "
            "for live AI fact-checking."
        ),
        "evidence": ["Manual check logged in local scrapbook."],
        "red_flags": ["Verify primary sources before sharing."],
        "sources": ["Official government/health/scientific advisories"],
    }


TRENDING_RUMORS = [
    {
        "title": "Drinking hot lemon water with baking soda cures all cancers overnight",
        "category": "Health & Wellness",
        "risk": "HIGH RISK",
        "summary": "Viral WhatsApp/social forward falsely claiming alkaline drinks replace medical treatment.",
    },
    {
        "title": "New government tax automatically deducts 15% from every UPI/bank transfer",
        "category": "Finance & Policy",
        "risk": "HIGH RISK",
        "summary": "Recycled panic message misrepresenting standard merchant interchange rules.",
    },
    {
        "title": "NASA warns a 7-day solar storm will shut down all global electricity next Tuesday",
        "category": "Science & Space",
        "risk": "MODERATE RISK",
        "summary": "Exaggerated headline distorting routine solar flare space-weather advisories.",
    },
    {
        "title": "A 2026 study proved drinking 2 cups of green tea lowers resting blood pressure",
        "category": "Nutrition",
        "risk": "LOW RISK",
        "summary": "Partially grounded claim that often overstates modest clinical trial averages.",
    },
]

QUIZ_QUESTIONS = [
    {
        "question": "A viral forward screams: 'SHARE BEFORE THEY DELETE THIS! Doctors are hiding this 1-ingredient cure!' What is the biggest red flag?",
        "options": [
            "It cites a peer-reviewed journal DOI",
            "Urgency pressure + conspiracy framing + miracle cure claim",
            "It lists the study's sample size",
        ],
        "answer": 1,
        "explanation": "Manipulative posts manufacture urgency ('share before deleted') and claim secret suppression to bypass critical thinking.",
    },
    {
        "question": "An article shares a real photo from a 2018 flood and claims it happened yesterday in your city. What type of misinformation is this?",
        "options": [
            "Satire / Parody",
            "False Context (recycled authentic media)",
            "Deepfake audio",
        ],
        "answer": 1,
        "explanation": "False context uses a genuine image or video stripped of its original date/location to mislead viewers.",
    },
    {
        "question": "Which source is strongest when verifying a new national health advisory?",
        "options": [
            "A screenshot of a social media post with 50,000 likes",
            "An anonymous blog with no author names",
            "The official health ministry or WHO press release page",
        ],
        "answer": 2,
        "explanation": "Primary official institutions publish verifiable, dated advisories directly.",
    },
    {
        "question": "Why should you check the publication date before sharing breaking news?",
        "options": [
            "Old resolved events are frequently recirculated as current emergencies",
            "Older articles always contain false facts",
            "Dates only matter for sports scores",
        ],
        "answer": 0,
        "explanation": "Zombie rumors resurface every year when users share old headlines without checking the timestamp.",
    },
]


@app.route("/")
def index():
    return render_template(
        "index.html",
        engine_mode=_get_engine_label(),
        trending=TRENDING_RUMORS,
        quiz=QUIZ_QUESTIONS,
    )


@app.route("/api/state", methods=["GET"])
def api_state():
    history = storage.data.get("history", [])
    tallies = {"TRUE": 0, "FALSE": 0, "PARTLY": 0, "UNVERIFIED": 0}
    for item in history:
        v = str(item.get("verdict", "UNVERIFIED")).upper()
        if "TRUE" in v and "PARTLY" not in v:
            tallies["TRUE"] += 1
        elif "FALSE" in v:
            tallies["FALSE"] += 1
        elif "PARTLY" in v:
            tallies["PARTLY"] += 1
        else:
            tallies["UNVERIFIED"] += 1

    return jsonify({
        "engine_mode": _get_engine_label(),
        "history": history,
        "watchlist": storage.data.get("watchlist", []),
        "alerts": storage.data.get("alerts", []),
        "tallies": tallies,
    })


@app.route("/api/check", methods=["POST"])
def api_check():
    payload = request.get_json(silent=True) or {}
    claim = str(payload.get("claim", "")).strip()
    if not claim:
        return jsonify({"error": "Please enter a claim to check."}), 400

    result = _run_claim_verification(claim)
    entry = {
        "id": datetime.now().strftime("%Y%m%d%H%M%S%f")[:17],
        "timestamp": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "claim": claim,
        "verdict": result.get("verdict", "UNVERIFIED"),
        "score": int(result.get("score", 50)),
        "summary": result.get("summary", ""),
        "evidence": result.get("evidence", []),
        "red_flags": result.get("red_flags", []),
        "sources": result.get("sources", []),
    }
    storage.add_history(entry)
    return jsonify({"entry": entry})


@app.route("/api/compare", methods=["POST"])
def api_compare():
    payload = request.get_json(silent=True) or {}
    claim_a = str(payload.get("claim_a", "")).strip()
    claim_b = str(payload.get("claim_b", "")).strip()
    if not claim_a or not claim_b:
        return jsonify({"error": "Please enter both Claim A and Claim B."}), 400

    if callable(_COMPARE_FN):
        try:
            res = _COMPARE_FN(claim_a, claim_b)
            return jsonify({"comparison": str(res)})
        except TypeError:
            pass

    ai_text = _gemini_raw_prompt(
        f"Compare these two claims side-by-side for accuracy, evidence quality, and red flags:\n"
        f"Claim A: {claim_a}\nClaim B: {claim_b}"
    )
    if ai_text:
        return jsonify({"comparison": ai_text})

    a = _run_claim_verification(claim_a)
    b = _run_claim_verification(claim_b)
    text = (
        f"Claim A: {claim_a}\n"
        f"  Verdict: {a['verdict']} ({a['score']}/100) — {a['summary']}\n\n"
        f"Claim B: {claim_b}\n"
        f"  Verdict: {b['verdict']} ({b['score']}/100) — {b['summary']}"
    )
    return jsonify({"comparison": text})


@app.route("/api/bias", methods=["POST"])
def api_bias():
    payload = request.get_json(silent=True) or {}
    text = str(payload.get("text", "")).strip()
    if not text:
        return jsonify({"error": "Please paste text to analyze."}), 400

    if callable(_BIAS_FN):
        try:
            res = _BIAS_FN(text)
            return jsonify({"analysis": str(res)})
        except TypeError:
            pass

    ai_text = _gemini_raw_prompt(
        "Analyze the following text for emotional framing, bias, rhetorical red flags, "
        f"and strength of evidence:\n\n{text}"
    )
    if ai_text:
        return jsonify({"analysis": ai_text})

    check = _run_claim_verification(text)
    flags = ", ".join(check.get("red_flags", [])) or "None flagged"
    analysis = (
        f"Verdict Estimate: {check.get('verdict', 'UNVERIFIED')} "
        f"(Score: {check.get('score', 50)}/100)\n"
        f"Summary: {check.get('summary', '')}\n"
        f"Red Flags: {flags}"
    )
    return jsonify({"analysis": analysis})


@app.route("/api/watchlist", methods=["POST"])
def api_watchlist_add():
    payload = request.get_json(silent=True) or {}
    claim = str(payload.get("claim", "")).strip()
    if not claim:
        return jsonify({"error": "Please enter a claim to track."}), 400
    res = _run_claim_verification(claim)
    item = {
        "id": datetime.now().strftime("%Y%m%d%H%M%S"),
        "claim": claim,
        "verdict": res.get("verdict", "UNVERIFIED"),
        "score": int(res.get("score", 50)),
        "last_checked": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "notes": res.get("summary", ""),
    }
    storage.add_watchlist(item)
    return jsonify({"item": item})


@app.route("/api/watchlist/recheck/<item_id>", methods=["POST"])
def api_watchlist_recheck(item_id: str):
    watchlist = storage.data.get("watchlist", [])
    target = next((w for w in watchlist if str(w.get("id")) == item_id), None)
    if not target:
        return jsonify({"error": "Watchlist item not found."}), 404
    res = _run_claim_verification(target["claim"])
    target["verdict"] = res.get("verdict", "UNVERIFIED")
    target["score"] = int(res.get("score", 50))
    target["last_checked"] = datetime.now().strftime("%Y-%m-%d %H:%M")
    target["notes"] = res.get("summary", "")
    storage.save()
    return jsonify({"item": target})


@app.route("/api/alerts", methods=["POST"])
def api_alerts_add():
    payload = request.get_json(silent=True) or {}
    title = str(payload.get("title", "")).strip()
    detail = str(payload.get("detail", "")).strip()
    severity = str(payload.get("severity", "HIGH")).upper()
    if not title:
        return jsonify({"error": "Alert title is required."}), 400
    alert = {
        "id": datetime.now().strftime("%Y%m%d%H%M%S"),
        "title": title,
        "detail": detail or "Reported via FACT NOVA Web Scrapbook.",
        "severity": severity,
        "date": datetime.now().strftime("%Y-%m-%d"),
        "read": False,
    }
    storage.data.setdefault("alerts", []).insert(0, alert)
    storage.save()
    return jsonify({"alert": alert})


@app.route("/api/alerts/mark-read", methods=["POST"])
def api_alerts_read():
    for a in storage.data.get("alerts", []):
        a["read"] = True
    storage.save()
    return jsonify({"ok": True})


@app.route("/api/history/<entry_id>", methods=["DELETE"])
def api_history_delete(entry_id: str):
    hist = storage.data.get("history", [])
    storage.data["history"] = [h for h in hist if str(h.get("id")) != entry_id]
    storage.save()
    return jsonify({"ok": True})


@app.route("/api/export", methods=["GET"])
def api_export():
    lines = [
        "====================================================",
        "  FACT NOVA — GREEN SCRAPBOOK FIELD REPORT",
        f"  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        "====================================================",
        "",
        "Note: Fact Nova gives an AI-assisted estimate, not a final ruling. Verify with official sources.",
        "",
        "--- SAVED CLIPPINGS ---",
    ]
    for idx, h in enumerate(storage.data.get("history", []), 1):
        lines.append(f"{idx}. [{h.get('verdict')}] ({h.get('score')}/100) {h.get('claim')}")
        lines.append(f"   Summary: {h.get('summary')}")
        lines.append("")

    report_text = "\n".join(lines)
    return Response(
        report_text,
        mimetype="text/plain",
        headers={"Content-Disposition": "attachment;filename=factnova_report.txt"},
    )


if __name__ == "__main__":
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)