"""
simulator.py
============
Simulates real-time smart grid sensor data for Nigerian distribution feeders.
Generates transformer telemetry, fault events, and outage alerts.

Author: Ella | NSERC Portfolio CLD-001
"""

import json
import time
import random
import math
import os
import psycopg2
from dotenv import load_dotenv
from datetime import datetime, timezone, timedelta
from dataclasses import dataclass, asdict
from typing import Optional

load_dotenv()
random.seed()

# ── Nigerian Grid Topology ──────────────────────────────────────
FEEDERS = [
    {"id": "ABJ-F01", "disco": "Abuja DisCo",         "lga": "Municipal",      "capacity_kva": 500,  "load_class": "mixed"},
    {"id": "ABJ-F02", "disco": "Abuja DisCo",         "lga": "Gwagwalada",     "capacity_kva": 300,  "load_class": "residential"},
    {"id": "IKJ-F01", "disco": "Ikeja DisCo",         "lga": "Ikeja",          "capacity_kva": 1000, "load_class": "commercial"},
    {"id": "IKJ-F02", "disco": "Ikeja DisCo",         "lga": "Agege",          "capacity_kva": 750,  "load_class": "industrial"},
    {"id": "EKO-F01", "disco": "Eko DisCo",           "lga": "Victoria Island","capacity_kva": 2000, "load_class": "commercial"},
    {"id": "EKO-F02", "disco": "Eko DisCo",           "lga": "Surulere",       "capacity_kva": 800,  "load_class": "residential"},
    {"id": "KAN-F01", "disco": "Kano DisCo",          "lga": "Fagge",          "capacity_kva": 600,  "load_class": "mixed"},
    {"id": "PHC-F01", "disco": "Port Harcourt DisCo", "lga": "GRA",            "capacity_kva": 1500, "load_class": "industrial"},
    {"id": "IBD-F01", "disco": "Ibadan DisCo",        "lga": "Ibadan North",   "capacity_kva": 400,  "load_class": "residential"},
    {"id": "YOL-F01", "disco": "Yola DisCo",          "lga": "Yola North",     "capacity_kva": 200,  "load_class": "residential"},
]

FAULT_TYPES = [
    "Phase Imbalance", "Overvoltage", "Undervoltage", "Overcurrent",
    "Earth Fault", "Harmonic Distortion", "Thermal Overload",
    "Conductor Sag", "Insulation Failure", "Transformer Oil Leak",
]

THRESHOLDS = {
    "voltage_pu_low":    0.90,
    "voltage_pu_high":   1.10,
    "load_pct_warning":  80,
    "load_pct_critical": 95,
    "temperature_warn":  70,
    "temperature_crit":  85,
    "power_factor_low":  0.80,
}

SLA_MINUTES = {
    "OV01": 30, "UV01": 60, "OL02": 15,
    "OL01": 60, "TH02": 10, "PF01": 480, "OUTAGE": 5,
}

ESCALATION = {
    "OV01":   ["ops_team"],
    "UV01":   ["ops_team"],
    "OL02":   ["ops_team", "management", "nerc_reporting"],
    "OL01":   ["ops_team"],
    "TH02":   ["ops_team", "management"],
    "PF01":   ["maintenance"],
    "OUTAGE": ["ops_team", "management", "customers"],
}


@dataclass
class TransformerReading:
    reading_id:        str
    timestamp:         str
    feeder_id:         str
    disco:             str
    lga:               str
    voltage_pu:        float
    voltage_phase_a_v: float
    voltage_phase_b_v: float
    voltage_phase_c_v: float
    current_a:         float
    load_kva:          float
    load_pct:          float
    power_factor:      float
    frequency_hz:      float
    temperature_c:     float
    oil_level_pct:     float
    status:            str
    alert_code:        Optional[str]
    alert_message:     Optional[str]
    is_energised:      bool
    sla_deadline:      Optional[str]
    escalation_path:   Optional[str]


class GridSimulator:
    def __init__(self, interval_seconds=10, fault_probability=0.04):
        self.interval = interval_seconds
        self.fault_prob = fault_probability
        self.feeder_states = {
            f["id"]: {"energised": True, "outage_start": None}
            for f in FEEDERS
        }
        self.reading_count = 0
        self.alert_count = 0

    def _hour_load_factor(self):
        hour = datetime.now().hour
        peak = 0.95 + 0.35 * math.exp(-0.5 * ((hour - 19) / 3) ** 2)
        morning = 0.20 * math.exp(-0.5 * ((hour - 8) / 2) ** 2)
        return min(peak + morning, 1.0)

    def _generate_reading(self, feeder):
        fid = feeder["id"]
        energised = self.feeder_states[fid]["energised"]
        hour_factor = self._hour_load_factor()

        class_base = {"residential": 0.45, "commercial": 0.60,
                      "industrial": 0.70, "mixed": 0.50}
        base_pct = class_base.get(feeder["load_class"], 0.50)
        load_pct = base_pct * hour_factor * random.uniform(0.85, 1.15) * 100

        load_kva = (feeder["capacity_kva"] * load_pct / 100) if energised else 0.0
        nominal_v = 415

        voltage_sag = max(0, (load_pct - 70) * 0.002)
        v_pu = (1.0 - voltage_sag + random.gauss(0, 0.02)) if energised else 0.0
        v_pu = round(max(0, v_pu), 4)

        voltage_a = round(nominal_v * v_pu + random.uniform(-5, 5), 1)
        voltage_b = round(nominal_v * v_pu + random.uniform(-8, 8), 1)
        voltage_c = round(nominal_v * v_pu + random.uniform(-8, 8), 1)

        current_a = round((load_kva * 1000) / (1.732 * nominal_v + 0.001), 2)
        pf = round(random.uniform(0.75, 0.98), 3) if energised else 0.0
        freq = round(random.gauss(50.0, 0.15), 2) if energised else 0.0
        temp = round(30 + (load_pct / 100) * 55 + random.gauss(0, 3), 1)
        oil = round(random.uniform(75, 100) - (temp - 30) * 0.1, 1)

        status = "NORMAL"
        code = None
        msg = None
        sla = None
        esc = None

        if not energised:
            status, code = "FAULT", "OUTAGE"
            msg = f"Feeder {fid} de-energised"
        elif v_pu > THRESHOLDS["voltage_pu_high"]:
            status, code = "CRITICAL", "OV01"
            msg = f"Overvoltage: {v_pu:.3f} pu"
        elif v_pu < THRESHOLDS["voltage_pu_low"]:
            status, code = "WARNING", "UV01"
            msg = f"Undervoltage: {v_pu:.3f} pu"
        elif load_pct > THRESHOLDS["load_pct_critical"]:
            status, code = "CRITICAL", "OL02"
            msg = f"Critical overload: {load_pct:.1f}%"
        elif load_pct > THRESHOLDS["load_pct_warning"]:
            status, code = "WARNING", "OL01"
            msg = f"High load: {load_pct:.1f}%"
        elif temp > THRESHOLDS["temperature_crit"]:
            status, code = "CRITICAL", "TH02"
            msg = f"Critical temperature: {temp}°C"
        elif pf < THRESHOLDS["power_factor_low"] and energised:
            status, code = "WARNING", "PF01"
            msg = f"Low power factor: {pf:.3f}"

        if code:
            self.alert_count += 1
            mins = SLA_MINUTES.get(code, 60)
            sla = (datetime.now(timezone.utc) +
                   timedelta(minutes=mins)).strftime("%Y-%m-%dT%H:%M:%SZ")
            esc = ", ".join(ESCALATION.get(code, ["ops_team"]))

        return TransformerReading(
            reading_id=f"{fid}-{int(time.time())}-{random.randint(1000,9999)}",
            timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
            feeder_id=fid, disco=feeder["disco"], lga=feeder["lga"],
            voltage_pu=v_pu,
            voltage_phase_a_v=voltage_a, voltage_phase_b_v=voltage_b,
            voltage_phase_c_v=voltage_c,
            current_a=current_a, load_kva=round(load_kva, 2),
            load_pct=round(load_pct, 2), power_factor=pf,
            frequency_hz=freq, temperature_c=temp, oil_level_pct=round(oil, 1),
            status=status, alert_code=code, alert_message=msg,
            is_energised=energised, sla_deadline=sla,
            escalation_path=esc,
        )

    def _maybe_inject_fault(self, feeder):
        fid = feeder["id"]
        state = self.feeder_states[fid]

        if not state["energised"] and state["outage_start"]:
            elapsed = time.time() - state["outage_start"]
            if elapsed > random.uniform(180, 600):
                state["energised"] = True
                state["outage_start"] = None
                return f"[RESTORED] {fid} — auto-recloser restored supply"
            return None

        if state["energised"] and random.random() < self.fault_prob:
            state["energised"] = False
            state["outage_start"] = time.time()
            fault = random.choice(FAULT_TYPES)
            customers = int(feeder["capacity_kva"] / 10 * random.uniform(0.5, 2.0))
            return f"[OUTAGE] {fid} ({feeder['disco']}) — {fault} | ~{customers:,} customers affected"

        return None

    def _persist_readings(self, connection, readings):
        rows = [
            (
                r.reading_id, r.timestamp, r.feeder_id, r.disco, r.lga,
                r.voltage_pu, r.voltage_phase_a_v, r.voltage_phase_b_v,
                r.voltage_phase_c_v, r.current_a, r.load_kva, r.load_pct,
                r.power_factor, r.frequency_hz, r.temperature_c,
                r.oil_level_pct, r.status, r.alert_code, r.alert_message,
                r.is_energised, r.sla_deadline, r.escalation_path,
            )
            for r in readings
        ]
        with connection.cursor() as cursor:
            cursor.executemany(
                """
                INSERT INTO grid_readings (
                    reading_id, timestamp, feeder_id, disco, lga, voltage_pu,
                    voltage_a, voltage_b, voltage_c, current_a, load_kva,
                    load_pct, power_factor, frequency_hz, temperature_c,
                    oil_level_pct, status, alert_code, alert_message,
                    is_energised, sla_deadline, escalation_path
                ) VALUES (
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s
                )
                """,
                rows,
            )
        connection.commit()

    def run(self, max_iterations=None, output_file=None):
        print(f"Smart Grid Simulator — {len(FEEDERS)} feeders | interval={self.interval}s")
        print(f"Fault probability: {self.fault_prob*100:.1f}% per feeder per interval")
        print("Press Ctrl+C to stop\n")

        iteration = 0
        database_url = os.getenv("DATABASE_URL")
        connection = psycopg2.connect(database_url) if database_url else None
        if connection:
            print("PostgreSQL persistence enabled")
        else:
            print("DATABASE_URL is not set; writing only to the JSONL output file")

        try:
            while max_iterations is None or iteration < max_iterations:
                readings = []
                events = []

                for feeder in FEEDERS:
                    r = self._generate_reading(feeder)
                    e = self._maybe_inject_fault(feeder)
                    readings.append(r)
                    if e:
                        events.append(e)

                self.reading_count += len(readings)
                alerts = [r for r in readings if r.status != "NORMAL"]

                ts = datetime.now().strftime("%H:%M:%S")
                print(f"[{ts}] Readings: {len(readings)} | "
                      f"Alerts: {len(alerts)} | "
                      f"Events: {len(events)} | "
                      f"Total alerts: {self.alert_count}")

                for a in alerts:
                    icon = "🔴" if a.status == "CRITICAL" else "🟡"
                    print(f"  {icon} [{a.status}] {a.feeder_id} — {a.alert_message}")
                for e in events:
                    icon = "🔴" if "OUTAGE" in e else "🟢"
                    print(f"  {icon} {e}")

                if connection:
                    self._persist_readings(connection, readings)

                if output_file:
                    os.makedirs(os.path.dirname(output_file) or ".", exist_ok=True)
                    with open(output_file, "a", encoding="utf-8") as f:
                        for r in readings:
                            f.write(json.dumps(asdict(r)) + "\n")

                iteration += 1
                time.sleep(self.interval)

        except KeyboardInterrupt:
            print(f"\nStopped after {iteration} iterations | "
                  f"{self.reading_count} readings | {self.alert_count} alerts")
        finally:
            if connection:
                connection.close()


if __name__ == "__main__":
    sim = GridSimulator(interval_seconds=5, fault_probability=0.05)
    iterations = int(os.getenv("SIMULATOR_ITERATIONS", "120"))
    sim.run(max_iterations=iterations, output_file="simulator/readings.jsonl")
