"""JSON persistence and default scrapbook data for FACT NOVA."""

from __future__ import annotations

from datetime import datetime
import json
import os
from typing import Any


def _default_data() -> dict[str, Any]:
    today = datetime.now().strftime("%Y-%m-%d")
    return {
        "history": [
            {
                "id": "demo-1",
                "date": today,
                "claim": "Drinking warm lemon water every morning cures all viral infections.",
                "verdict": "FALSE",
                "confidence": 92,
                "evidence_score": 15,
                "reasoning": (
                    "Warm lemon water can be soothing and supports hydration, "
                    "but it does not cure or prevent viral infections."
                ),
                "sources": ["WHO myth-busters / public health guidance", "Peer-reviewed clinical guidance"],
                "bias_notes": "Overstated cure claim using absolute wording ('cures all').",
            },
            {
                "id": "demo-2",
                "date": today,
                "claim": "Heavy monsoon rain caused waterlogging in parts of the city yesterday.",
                "verdict": "PARTLY",
                "confidence": 64,
                "evidence_score": 52,
                "reasoning": (
                    "Localized waterlogging after heavy rain is plausible, "
                    "but exact streets, timestamps, and municipal reports need confirmation."
                ),
                "sources": ["Local meteorological bulletin", "Municipal civic updates"],
                "bias_notes": "Broad location phrasing ('parts of the city') lacks exact boundaries.",
            },
        ],
        "alerts": [
            {
                "id": "alert-1",
                "date": today,
                "topic": "Health & Wellness",
                "title": "Viral forward claiming a single household drink prevents seasonal flu",
                "severity": "HIGH",
                "read": False,
            },
            {
                "id": "alert-2",
                "date": today,
                "topic": "Civic & Weather",
                "title": "Old storm/flood clip resurfacing during current rainy spell",
                "severity": "MEDIUM",
                "read": False,
            },
            {
                "id": "alert-3",
                "date": today,
                "topic": "Finance & Schemes",
                "title": "Unverified message promising instant cash deposit via unknown link",
                "severity": "HIGH",
                "read": True,
            },
        ],
        "tracked_claims": [],
        "trending_rumors": [
            {
                "rumor": "Forwarded post claims banks are freezing accounts without prior notice",
                "risk_score": 84,
                "region": "National / Messaging Forwards",
                "status": "High Hoax Risk",
            },
            {
                "rumor": "Clip shared as 'today's highway accident' actually filmed months earlier",
                "risk_score": 76,
                "region": "Regional / Social Clips",
                "status": "Out-of-Context Media",
            },
            {
                "rumor": "Unverified health tip claims skipping meals speeds up fat loss safely",
                "risk_score": 68,
                "region": "Wellness / Social Feeds",
                "status": "Misleading Advice",
            },
        ],
    }


class ScrapbookStorage:
    """Manages factnova_data.json safely in the application folder."""

    def __init__(self, filename: str = "factnova_data.json") -> None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        self.filepath = os.path.join(base_dir, filename)
        self.data: dict[str, Any] = _default_data()
        self.load()

    def load(self) -> dict[str, Any]:
        """Load JSON data from disk, creating defaults if missing or corrupted."""
        if not os.path.exists(self.filepath):
            self.data = _default_data()
            self.save()
            return self.data

        try:
            with open(self.filepath, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if not isinstance(loaded, dict):
                raise ValueError("Root JSON is not an object")

            defaults = _default_data()
            for key, val in defaults.items():
                if key not in loaded:
                    loaded[key] = val

            self.data = loaded
        except Exception:
            self.data = _default_data()
            self.save()
        return self.data

    def save(self) -> None:
        """Persist current data to factnova_data.json."""
        try:
            with open(self.filepath, "w", encoding="utf-8") as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
        except Exception as exc:
            print(f"[Warning] Could not save {self.filepath}: {exc}")

    def add_history(self, claim: str, analysis: dict[str, Any]) -> None:
        """Prepend a claim check result to history and save."""
        entry = {
            "id": f"chk-{int(datetime.now().timestamp() * 1000)}",
            "date": datetime.now().strftime("%Y-%m-%d %H:%M"),
            "claim": claim.strip(),
            "verdict": analysis.get("verdict", "UNVERIFIED"),
            "confidence": int(analysis.get("confidence", 50)),
            "evidence_score": int(analysis.get("evidence_score", 30)),
            "reasoning": analysis.get("reasoning", ""),
            "sources": analysis.get("sources", []),
            "bias_notes": analysis.get("bias_notes", ""),
        }
        hist = self.data.setdefault("history", [])
        hist.insert(0, entry)
        self.data["history"] = hist[:200]
        self.save()

    def delete_history(self, index_zero_based: int) -> bool:
        """Delete a history record by 0-based index."""
        hist = self.data.get("history", [])
        if 0 <= index_zero_based < len(hist):
            hist.pop(index_zero_based)
            self.save()
            return True
        return False

    def mark_alert_read(self, index_zero_based: int) -> bool:
        """Mark an alert as read by 0-based index."""
        alerts = self.data.get("alerts", [])
        if 0 <= index_zero_based < len(alerts):
            alerts[index_zero_based]["read"] = True
            self.save()
            return True
        return False

    def add_alert(self, topic: str, title: str, severity: str = "MEDIUM") -> None:
        """Add a custom alert item."""
        alerts = self.data.setdefault("alerts", [])
        alerts.insert(
            0,
            {
                "id": f"alr-{int(datetime.now().timestamp() * 1000)}",
                "date": datetime.now().strftime("%Y-%m-%d"),
                "topic": topic.strip() or "General",
                "title": title.strip(),
                "severity": severity.upper(),
                "read": False,
            },
        )
        self.save()

    def track_or_update_claim(self, claim: str, analysis: dict[str, Any]) -> tuple[dict[str, Any], bool]:
        """Track a claim or update it if already tracked. Returns (item, changed_flag)."""
        now_str = datetime.now().strftime("%Y-%m-%d %H:%M")
        verdict = analysis.get("verdict", "UNVERIFIED")
        conf = int(analysis.get("confidence", 50))
        norm = " ".join(claim.lower().split())

        tracked_list = self.data.setdefault("tracked_claims", [])
        for item in tracked_list:
            if " ".join(item.get("claim", "").lower().split()) == norm:
                prev_v = item.get("last_verdict")
                prev_c = int(item.get("last_confidence", conf))
                changed = (prev_v != verdict) or (abs(prev_c - conf) >= 15)
                item["last_verdict"] = verdict
                item["last_confidence"] = conf
                item["last_checked"] = now_str
                item.setdefault("history_log", []).append(
                    f"{now_str}: {verdict} ({conf}%)" + (" [CHANGED]" if changed else "")
                )
                self.save()
                return item, changed

        new_item = {
            "id": f"trk-{int(datetime.now().timestamp() * 1000)}",
            "claim": claim.strip(),
            "first_checked": now_str,
            "last_checked": now_str,
            "last_verdict": verdict,
            "last_confidence": conf,
            "history_log": [f"{now_str}: {verdict} ({conf}%) [INITIAL]"],
        }
        tracked_list.insert(0, new_item)
        self.save()
        return new_item, False