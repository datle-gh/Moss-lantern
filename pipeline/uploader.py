import argparse
import hashlib
import json
import logging
import os
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from pathlib import Path

from dotenv import dotenv_values
from openai import NotFoundError, OpenAI

from .storage import atomic_write

STRATEGY = {
    "type": "static", 
    "static": {
        "max_chunk_size_tokens": 4096, 
        "chunk_overlap_tokens": 0
        }
    }


def get_api_key():
    """Prefer runtime keys over .env and OPENAI_API_KEY over the API_KEY alias."""
    config = dotenv_values(
        Path(__file__).resolve().parents[1] / ".env", 
        interpolate=False, 
        encoding="utf-8-sig"
    )
    for source in (os.environ, config):
        for name in ("OPENAI_API_KEY", "API_KEY"):
            key = (source.get(name) or "").strip()
            if key:
                return key
    return None


def connect():
    """Create an OpenAI client for the upload job."""
    for logger in ("httpx", "httpx2", "openai"):
        logging.getLogger(logger).setLevel(logging.WARNING)
    key = get_api_key()
    if not key:
        raise ValueError("Set OPENAI_API_KEY or API_KEY in .env or the environment")
    return OpenAI(api_key=key, timeout=60, max_retries=2)


def describe_error(exc):
    """Format local errors and summarize API failures without dumping responses."""
    if isinstance(exc, (ValueError, FileNotFoundError)):
        return str(exc)
    return f"{type(exc).__name__} (HTTP {getattr(exc, 'status_code', '-')}, code {getattr(exc, 'code', '-')})"


def chunks(markdown):
    """Repeat source context and split on paragraph boundaries where possible."""
    title, source, body = markdown.split("\n\n", 2)
    header = f"{title}\n\n{source}\n\n".encode()
    budget = 3800 - len(header)
    if budget < 256 or not source.startswith("Article URL: ") or not body.strip():
        raise ValueError("Invalid article header or body")
    rest = body.encode()
    
    while rest:
        part = rest[:budget].decode("utf-8", errors="ignore").encode()
        if len(rest) > budget:
            for separator in (b"\n\n", b"\n", b" "):
                cut = part.rfind(separator, budget // 2)
                if cut >= 0:
                    part = part[:cut + len(separator)]
                    break
        yield header + part
        rest = rest[len(part):]


def load_documents(folder, article_id=None):
    """Yield each selected article's ID, metadata and chunks after verifying its hash."""
    manifest = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    for key, entry in manifest["articles"].items():
        if article_id and key != article_id:
            continue
        name = entry["filename"]
        path = folder / "articles" / name
        if (Path(name).name != name or not name.endswith(".md") or path.is_symlink()
                or not entry["url"].startswith("https://support.optisigns.com/hc/")):
            raise ValueError(f"Invalid tracked article {key}")
        raw = path.read_bytes()
        if hashlib.sha256(raw).hexdigest() != entry["content_hash"]:
            raise ValueError(f"Re-scrape article {key} before uploading (hash mismatch)")
        yield key, entry, list(chunks(raw.decode("utf-8")))


def save(path, state):
    """Persist the upload manifest or report as an atomic JSON replacement."""
    atomic_write(path, json.dumps(state, indent=2) + "\n")


def index_part(client, store_id, name, content):
    """Upload one Markdown part and return its file ID after indexing completes."""
    uploaded = client.files.create(file=(name, content, "text/markdown"), purpose="assistants")
    try:
        result = client.vector_stores.files.create_and_poll(
            vector_store_id=store_id, 
            file_id=uploaded.id, 
            chunking_strategy=STRATEGY,
            max_wait_seconds=180, 
            poll_interval_ms=3000,
        )
        if result.status != "completed":
            raise RuntimeError(f"Indexing failed: {result.status}")
        return uploaded.id
    except Exception:
        # Only delete our own newly created, uncommitted file.
        client.files.delete(uploaded.id)
        raise


def sync_uploads(client, folder, article_id=None):
    """Index changed articles and return per-article and per-chunk counts.

    Newly indexed parts stay on the cleanup list until the whole article
    succeeds. Only then does the previous version become eligible for removal.
    """
    documents = list(load_documents(folder, article_id))
    if not documents:
        raise ValueError("No tracked articles")
    path = folder / "upload_state.json"
    stores = client.vector_stores
    if path.exists():
        state = json.loads(path.read_text(encoding="utf-8"))
        store_id = state["vector_store_id"]
        remote = {f.id for f in stores.files.list(vector_store_id=store_id, limit=100)
                  if f.status == "completed"}
    else:
        store_id = stores.create(name="moss-lantern").id
        state = {"vector_store_id": store_id, "articles": {}, "retire": []}
        save(path, state)
        remote = set()

    counts = dict(added=0, updated=0, skipped=0, failed=0, chunks_indexed=0, parts_failed=0)
    jobs = {}
    staged = {}
    with ThreadPoolExecutor(max_workers=12) as pool:
        for key, entry, parts in documents:
            old = state["articles"].get(key)
            if old and old["content_hash"] == entry["content_hash"] and set(old["file_ids"]) <= remote:
                counts["skipped"] += 1
                continue
            staged[key] = {
                "content_hash": entry["content_hash"],
                "url": entry["url"],
                "file_ids": [], 
                "expected": len(parts)
            }
            for number, part in enumerate(parts, 1):
                name = f"{Path(entry['filename']).stem}-part-{number}.md"
                jobs[pool.submit(index_part, client, store_id, name, part)] = key

        logging.info("Indexing %d chunks from %d articles, skipping %d unchanged articles",
                     len(jobs), len(staged), counts["skipped"])
        
        for job in as_completed(jobs):
            key = jobs[job]
            record = staged[key]
            try:
                file_id = job.result()
            except Exception as exc:
                logging.error("Article %s: %s", key, describe_error(exc))
                counts["parts_failed"] += 1
                continue
            record["file_ids"].append(file_id)
            state["retire"].append(file_id)
            save(path, state)
            counts["chunks_indexed"] += 1
            if len(record["file_ids"]) == record["expected"]:
                old = state["articles"].get(key)
                if old:
                    state["retire"].extend(old["file_ids"])
                for file_id in record["file_ids"]:
                    state["retire"].remove(file_id)
                counts["updated" if old else "added"] += 1
                state["articles"][key] = record
                save(path, state)
                logging.info("Indexed article %s (%d chunks)", key, record["expected"])


    for record in staged.values():
        if len(record["file_ids"]) < record["expected"]:
            counts["failed"] += 1
    save(path, state)


    # Retire old versions only after the replacement has finished indexing.
    for file_id in list(state["retire"]):
        try:
            stores.files.delete(file_id, vector_store_id=store_id)
        except NotFoundError:
            pass
        except Exception as exc:
            logging.error("Detach failed: %s", describe_error(exc))
            continue
        state["retire"].remove(file_id)
        save(path, state)


    report = {
              "completed_at": datetime.now(timezone.utc).isoformat(), **counts,
              "files_succeeded": counts["added"] + counts["updated"],
              "total_active_articles": len(state["articles"]),
              "cleanup_pending": len(state["retire"]),
              "total_active_chunks": sum(len(a["file_ids"]) for a in state["articles"].values())
            }
    save(folder / "last_upload.json", report)
    return report


def run_upload(folder, article_id=None):
    """Log the upload result and return a nonzero exit code for incomplete work."""
    try:
        client = connect()
        report = sync_uploads(client, folder, article_id)
        logging.info("Upload %s", json.dumps(report))
        return int(bool(report["failed"] or report["cleanup_pending"]))
    except Exception as exc:
        logging.error("Upload failed: %s", describe_error(exc))
        return 1


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--data-dir", type=Path, default=Path("data"))
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    parser.add_argument("--article-id", help="Sync only this locally tracked ID")
    args = parser.parse_args()
    raise SystemExit(run_upload(args.data_dir, args.article_id))
