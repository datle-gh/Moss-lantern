"""Publish one sanitized summary per UTC day from the Railway production cron."""
import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

SERVICE = ["--service", "Moss-lantern", "--environment", "production"]
COUNTS = ("added", "updated", "skipped")
SCRAPE = ("fetched", *COUNTS)
UPLOAD = (*COUNTS, "failed", "chunks_indexed", "parts_failed", "files_succeeded",
          "total_active_articles", "cleanup_pending", "total_active_chunks")


def railway(*args):
    # Do not forward CLI diagnostics or raw application logs into a public workflow.
    result = subprocess.run([shutil.which("railway") or "railway", *args, *SERVICE, "--json"],
                            capture_output=True, text=True, encoding="utf-8", timeout=90)
    if result.returncode:
        raise RuntimeError(f"Railway {args[0]} failed. Check project token and service access.")
    return result.stdout


def parse_time(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def summary(raw, start, end):
    reports = {}
    for line in raw.splitlines():
        if not line.strip():
            continue
        event = json.loads(line)
        message = event.get("message", "")
        for label, prefix, fields in (("Scrape", "INFO ", SCRAPE), ("Upload", "INFO Upload ", UPLOAD)):
            if not message.startswith(prefix + "{"):
                continue
            values = json.loads(message[len(prefix):])
            if not start <= parse_time(values["completed_at"]) <= end:
                continue
            if not all(type(values.get(k)) is int and values[k] >= 0 for k in fields):
                raise ValueError(f"Invalid {label} counters")
            reports[label] = {k: values[k] for k in fields}
    return reports


def main():
    runs = json.loads(railway("cron", "list", "--limit", "10"))
    if not runs:
        raise RuntimeError("No cron runs found.")
    cutoff = (datetime.now(timezone.utc) - timedelta(days=2)).date()
    for run in sorted(runs, key=lambda r: r["createdAt"], reverse=True):
        start = parse_time(run["createdAt"])
        path = Path("logs") / f"railway-{start.date()}.txt"
        if path.exists() or not run.get("completedAt") or start.date() < cutoff:
            continue
        end = parse_time(run["completedAt"])
        status = run["status"]
        if status not in {"EXITED", "FAILED", "CRASHED", "SKIPPED", "REMOVED"}:
            raise ValueError("Unrecognized Railway run status")
        # Railway can deliver buffered logs after the container exits.
        raw = railway("logs", run["deploymentId"], "--since", start.replace(microsecond=0).isoformat(),
                      "--until", (end + timedelta(minutes=1)).replace(microsecond=0).isoformat())
        reports = summary(raw, start, end)
        if status == "EXITED" and len(reports) != 2:
            raise RuntimeError(f"Incomplete logs for {start.date()}. Retry once logs are available.")
        lines = ["Moss-lantern | Railway production cron job",
                 f"Started: {start.isoformat()}", f"Finished: {end.isoformat()}",
                 f"Status: {status}", ""]
        for label in ("Scrape", "Upload"):
            lines.append(label)
            if label in reports:
                lines.extend(f"  {key}: {value}" for key, value in reports[label].items())
            else:
                lines.append("  No summary available.")
        path.parent.mkdir(exist_ok=True)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"Saved {path}")


if __name__ == "__main__":
    main()
