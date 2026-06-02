"""
alert_processor.py
==================
Azure Function logic — receives grid sensor readings,
applies threshold rules, and returns structured alerts with
SLA deadlines and escalation paths.

Deploy as Azure Function App (Python 3.11, HTTP trigger).
Author: Ella | NSERC Portfolio CLD-001
"""

import json
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, asdict
from typing import Optional


ESCALATION_RULES = {
    "OV01":   {"severity": "HIGH",     "notify": ["ops_team"],                              "sla_minutes": 30},
    "UV01":   {"severity": "MEDIUM",   "notify": ["ops_team"],                              "sla_minutes": 60},
    "OL02":   {"severity": "CRITICAL", "notify": ["ops_team", "management", "nerc"],        "sla_minutes": 15},
    "OL01":   {"severity": "MEDIUM",   "notify": ["ops_team"],                              "sla_minutes": 60},
    "TH02":   {"severity": "CRITICAL", "notify": ["ops_team", "management"],                "sla_minutes": 10},
    "PF01":   {"severity": "LOW",      "notify": ["maintenance"],                           "sla_minutes": 480},
    "OUTAGE": {"severity": "CRITICAL", "notify": ["ops_team", "management", "customers"],   "sla_minutes": 5},
}

RECOMMENDED_ACTIONS = {
    "OV01":   "Dispatch crew to inspect voltage regulator. Check tap changer position.",
    "UV01":   "Monitor load and check upstream feeder capacity. Notify affected customers.",
    "OL02":   "Immediate load shedding required. Activate emergency generator banks.",
    "OL01":   "Alert maintenance. Schedule demand-side management for peak hours.",
    "TH02":   "Emergency shutdown may be required. Dispatch thermal inspection team.",
    "PF01":   "Schedule capacitor bank inspection for next maintenance window.",
    "OUTAGE": "Dispatch field crew. Check for vandalism or fallen conductors. Activate auto-recloser.",
}


@dataclass
class ProcessedAlert:
    alert_id:          str
    processed_at:      str
    feeder_id:         str
    disco:             str
    lga:               str
    alert_code:        str
    alert_message:     str
    severity:          str
    escalation_path:   list
    sla_deadline:      str
    sla_minutes:       int
    voltage_pu:        Optional[float]
    load_pct:          Optional[float]
    temperature_c:     Optional[float]
    reading_timestamp: str
    recommended_action: str


def process_reading(reading: dict) -> Optional[ProcessedAlert]:
    """Evaluate a sensor reading and return an alert if thresholds are breached."""
    code = reading.get("alert_code")
    if not code or reading.get("status") == "NORMAL":
        return None

    rule = ESCALATION_RULES.get(code, {
        "severity": "UNKNOWN", "notify": ["ops_team"], "sla_minutes": 60
    })

    now = datetime.now(timezone.utc)
    sla = (now + timedelta(minutes=rule["sla_minutes"])).strftime("%Y-%m-%dT%H:%M:%SZ")

    return ProcessedAlert(
        alert_id=f"ALT-{reading.get('feeder_id','UNK')}-{int(now.timestamp())}",
        processed_at=now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        feeder_id=reading.get("feeder_id", "UNKNOWN"),
        disco=reading.get("disco", "UNKNOWN"),
        lga=reading.get("lga", "UNKNOWN"),
        alert_code=code,
        alert_message=reading.get("alert_message", ""),
        severity=rule["severity"],
        escalation_path=rule["notify"],
        sla_deadline=sla,
        sla_minutes=rule["sla_minutes"],
        voltage_pu=reading.get("voltage_pu"),
        load_pct=reading.get("load_pct"),
        temperature_c=reading.get("temperature_c"),
        reading_timestamp=reading.get("timestamp", ""),
        recommended_action=RECOMMENDED_ACTIONS.get(code, "Review and escalate to operations team."),
    )


def main(reading_json: str) -> dict:
    """
    Entry point for Azure Function.
    In production, replace with:
        import azure.functions as func
        def main(req: func.HttpRequest) -> func.HttpResponse
    """
    try:
        reading = json.loads(reading_json)
    except json.JSONDecodeError as e:
        return {"error": f"Invalid JSON: {e}"}

    alert = process_reading(reading)

    if alert is None:
        return {
            "status": "OK",
            "message": f"Reading from {reading.get('feeder_id','?')} is within normal parameters",
            "alert_generated": False,
        }

    print(f"ALERT [{alert.severity}] {alert.feeder_id}: {alert.alert_message}")
    print(f"  SLA: resolve within {alert.sla_minutes} minutes by {alert.sla_deadline}")
    print(f"  Notify: {', '.join(alert.escalation_path)}")
    print(f"  Action: {alert.recommended_action}")

    return {
        "status": "ALERT_RAISED",
        "alert": asdict(alert),
        "alert_generated": True,
    }


if __name__ == "__main__":
    # Test with a sample CRITICAL reading
    sample = {
        "feeder_id": "ABJ-F01", "disco": "Abuja DisCo", "lga": "Municipal",
        "timestamp": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "voltage_pu": 0.87, "load_pct": 96.4, "temperature_c": 72.1,
        "status": "CRITICAL", "alert_code": "OL02",
        "alert_message": "Critical overload: 96.4%", "is_energised": True,
    }
    result = main(json.dumps(sample))
    print("\nFull result:")
    print(json.dumps(result, indent=2))
