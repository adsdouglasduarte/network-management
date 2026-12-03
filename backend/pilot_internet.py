"""Observe internet interruptions from the running local pilot."""

import os
import subprocess
from datetime import datetime, timedelta
from time import monotonic, sleep
from uuid import uuid4

import psycopg
from psycopg.types.json import Jsonb

from .internet_targets import load_targets

from agent.diagnostic_report import ip_json, run_probe
from agent.internet_health import TARGETS, internet_health

INTERVAL = 30
MAX_GAP = timedelta(seconds=60)


def sample(interface, extra=()):
    gateway = next((route["gateway"] for route in ip_json("route", "show", "default", "dev", interface)
                    if route.get("gateway")), None)
    if not gateway or run_probe(
        ["ping", "-4", "-n", "-I", interface, "-c", "1", "-W", "1", "--", gateway], 3
    ).returncode != 0:
        return None
    report = internet_health({}, None, extra)
    targets = report["targets"][:len(TARGETS)]
    if any(target["tcp_ok"] or target["http_status"] is not None for target in targets):
        state = "available"
    elif report["status"] == "unconfirmed":
        state = "unavailable"
    else:
        state = "uncertain"
    return (gateway, datetime.fromisoformat(report["observed_at"]), state), report["targets"]


class InternetIncident:
    def __init__(self):
        self.previous = None
        self.started = None
        self.confirmed = False
        self.event_id = None

    def observe(self, observation):
        if observation is None or observation[2] == "uncertain":
            self.__init__()
            return None
        gateway, now, state = observation
        if self.previous:
            previous_gateway, previous_time, _ = self.previous
            if previous_gateway != gateway or not timedelta(0) < now - previous_time <= MAX_GAP:
                self.__init__()
        if state == "unavailable" and self.previous:
            if self.started is None and self.previous[2] == "available":
                self.started = now
                self.event_id = uuid4()
            elif self.started is not None and self.previous[2] == "unavailable":
                self.confirmed = True
        self.previous = observation
        if state == "available":
            finished = (gateway, self.started, now, self.event_id) if self.confirmed else None
            self.started = None
            self.confirmed = False
            return finished
        return None


class InternetQuality:
    def __init__(self):
        self.previous = None
        self.bad = set()
        self.alerted = set()

    def observe(self, observation, targets):
        if not observation:
            self.previous = None
            self.bad.clear()
            return []
        gateway, now, state = observation
        if self.previous is None or self.previous[0] != gateway or not timedelta(0) < now - self.previous[1] <= MAX_GAP:
            self.bad.clear()
        self.previous = observation
        current = set()
        alerts = []
        for target in targets:
            ping = target["ping"]
            key = (target["destination"], gateway)
            average, loss = ping.get("average_ms"), ping.get("loss_percent")
            if ping["status"] != "success" or average is None or loss is None:
                continue
            if average < 100 and loss < 10:
                self.alerted.discard(key)
                continue
            current.add(key)
            if state == "available" and key in self.bad and key not in self.alerted:
                self.alerted.add(key)
                alerts.append({
                    "name": target["name"], "ip": target["address"], "average_ms": average,
                    "loss_percent": loss, "received": ping["received"], "sent": ping["sent"],
                })
        self.bad = current
        return alerts



def enqueue(dsn, tenant, site, agent, incident, quality=None):
    gateway, started, recovered, event_id = incident
    with psycopg.connect(dsn, connect_timeout=3) as connection:
        result = connection.execute("""
            INSERT INTO monitor.alerts
                (tenant_id, site_id, agent_id, device_id, event_id, kind, observed_at, internet_started_at, internet_quality)
            SELECT d.tenant_id, d.site_id, d.agent_id, d.id, %s, %s, %s, %s, %s
            FROM monitor.devices d
            JOIN monitor.agents a ON (a.tenant_id, a.id) = (d.tenant_id, d.agent_id)
            WHERE d.tenant_id = %s AND d.site_id = %s AND d.agent_id = %s
              AND d.ip_address = %s::inet AND d.inventory_state IS DISTINCT FROM 'conflict'
              AND a.revoked_at IS NULL
            ORDER BY (d.inventory_mac IS NOT NULL) DESC, d.id LIMIT 1
            ON CONFLICT DO NOTHING
        """, (event_id, "internet_quality" if quality else "internet_recovered", recovered, started,
              Jsonb(quality) if quality else None, tenant, site, agent, gateway))
        return result.rowcount == 1 or connection.execute("""
            SELECT 1 FROM monitor.alerts WHERE tenant_id = %s AND agent_id = %s AND event_id = %s
        """, (tenant, agent, event_id)).fetchone() is not None


def main():
    env = os.environ
    incident = InternetIncident()
    quality = InternetQuality()
    pending = []
    dsn, tenant, site, agent = (env[f"MONITOR_DISCOVERY_{key}"] for key in ("DSN", "TENANT", "SITE", "AGENT"))
    while True:
        started = monotonic()
        try:
            with psycopg.connect(dsn, connect_timeout=3) as connection:
                configured = load_targets(connection, tenant, site)
            extra = tuple((item["name"], item["destination"]) for item in configured)
            result = sample(env["MONITOR_DISCOVERY_INTERFACE"], extra)
        except (OSError, RuntimeError, ValueError, subprocess.SubprocessError, psycopg.Error):
            result = None
        observation, targets = result or (None, [])
        degradations = quality.observe(observation, targets)
        if degradations and observation:
            gateway, observed_at, _ = observation
            pending.append((monotonic(), (gateway, None, observed_at, uuid4()), degradations))
        finished = incident.observe(observation)
        if finished:
            pending.append((monotonic(), finished, None))
        pending = [entry for entry in pending if monotonic() - entry[0] < 180]
        if observation and observation[2] == "available":
            while pending:
                try:
                    if not enqueue(dsn, tenant, site, agent, *pending[0][1:]):
                        break
                except psycopg.Error:
                    break
                pending.pop(0)
        sleep(max(1, INTERVAL - (monotonic() - started)))


if __name__ == "__main__":
    main()
