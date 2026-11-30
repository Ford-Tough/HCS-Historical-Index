"""Harvest Box MCP folder listings from a Claude Code session transcript.

The Box MCP connector returns results to the agent, not to scripts. This pulls every
successful list_folder_content_by_folder_id result out of the session transcript (JSONL)
and writes it to cache/box/listings/{folder_id}_o{offset}.json so parsing never depends
on hand-transcribed IDs.

Usage: python src/harvest_box_listings.py <transcript.jsonl> [<transcript.jsonl> ...]
"""
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "cache" / "box" / "listings"
TOOL = "mcp__Box__list_folder_content_by_folder_id"
CONTENT_TOOL = "mcp__Box__get_file_content"
SEARCH_TOOL = "mcp__Box__search_files_keyword"
DETAILS_TOOL = "mcp__Box__get_folder_details"
DETAILS = ROOT / "cache" / "box" / "folder_details"
FILES = ROOT / "cache" / "box" / "files"
SEARCHES = ROOT / "cache" / "box" / "searches"
SAVED_RE = __import__("re").compile(r"Output has been saved to (\S+?\.txt)")


def result_text(content):
    if isinstance(content, str):
        return content
    parts = []
    for c in content or []:
        if isinstance(c, dict) and c.get("type") == "text":
            parts.append(c.get("text", ""))
    return "".join(parts)


def harvest(path):
    calls, saved = {}, 0
    for line in open(path, encoding="utf-8"):
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        msg = rec.get("message") or {}
        content = msg.get("content")
        if not isinstance(content, list):
            continue
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "tool_use" and block.get("name") in (TOOL, CONTENT_TOOL, SEARCH_TOOL, DETAILS_TOOL):
                calls[block["id"]] = (block.get("name"), block.get("input", {}))
            elif block.get("type") == "tool_result" and block.get("tool_use_id") in calls:
                name, inp = calls[block["tool_use_id"]]
                text = result_text(block.get("content"))
                if name == CONTENT_TOOL:
                    saved += save_content(inp, text)
                    continue
                if name == DETAILS_TOOL:
                    try:
                        det = json.loads(text)
                    except (json.JSONDecodeError, TypeError):
                        continue
                    DETAILS.mkdir(parents=True, exist_ok=True)
                    (DETAILS / f"{inp.get('folder_id')}.json").write_text(json.dumps(
                        {"input": inp, "transcript_ts": rec.get("timestamp"), "result": det}, indent=1))
                    saved += 1
                    continue
                if name == SEARCH_TOOL:
                    saved += save_search(inp, text, rec)
                    continue
                if block.get("is_error") or not text.lstrip().startswith("{"):
                    continue
                try:
                    data = json.loads(text)
                except json.JSONDecodeError:
                    continue
                if "entries" not in data:
                    continue
                fid, off = inp.get("folder_id"), int(inp.get("offset", 0) or 0)
                payload = {
                    "folder_id": fid,
                    "offset": off,
                    "limit": inp.get("limit"),
                    "harvested_at": datetime.now(timezone.utc).isoformat(),
                    "transcript_ts": rec.get("timestamp"),
                    "result": data,
                }
                (OUT / f"{fid}_o{off}.json").write_text(json.dumps(payload, indent=1))
                saved += 1
    return saved


def save_content(inp, text):
    """Cache file text. Large results were saved to disk by the harness; small ones are inline."""
    fid = inp.get("file_id")
    m = SAVED_RE.search(text or "")
    if m and Path(m.group(1)).exists():
        body = Path(m.group(1)).read_text()
    elif text and not text.startswith("Error"):
        body = text
    else:
        return 0
    FILES.mkdir(parents=True, exist_ok=True)
    (FILES / f"{fid}.txt").write_text(body)
    return 1


def save_search(inp, text, rec):
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, TypeError):
        return 0
    SEARCHES.mkdir(parents=True, exist_ok=True)
    qhash = hashlib.md5(json.dumps(inp, sort_keys=True).encode()).hexdigest()[:10]
    key = f"{inp.get('ancestor_folder_id', 'all')}_{qhash}"
    (SEARCHES / f"{key}.json").write_text(json.dumps({"input": inp, "transcript_ts": rec.get("timestamp"),
                                                       "result": data}, indent=1))
    return 1


if __name__ == "__main__":
    OUT.mkdir(parents=True, exist_ok=True)
    total = sum(harvest(p) for p in sys.argv[1:])
    print(f"saved {total} listing results to {OUT}")
