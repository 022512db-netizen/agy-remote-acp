#!/usr/bin/env python3
"""Zero-dependency local Antigravity CLI usage tracker & aggregator.

Reads official `$HOME/.gemini/antigravity-cli/conversations/*.db` and
`conversation_summaries.db` in read-only mode with WAL-aware incremental
caching, extracting exact token counts, cache hit rate, TTFT, generation
duration, tokens/sec, and estimated API reference cost.
"""

from __future__ import annotations

import csv
import datetime as _dt
import glob
import io
import os
import re
import sqlite3
import statistics
import threading
import time
from typing import Any

# Reference public API pricing (USD per 1M tokens) for subscription value estimation.
# Actual Antigravity CLI requests use the user's official Antigravity subscription quota.
MODEL_PRICING_PER_1M: list[tuple[str, tuple[float, float, float, float]]] = [
    # prefix -> (input_uncached, cache_read, cache_write, output)
    ("gemini-4-neon", (2.00, 0.20, 2.50, 12.00)),
    ("gemini-4-hydrogen", (1.25, 0.125, 1.56, 10.00)),
    ("gemini-4-carbon", (0.30, 0.03, 0.375, 2.50)),
    ("gemini-3.1-pro", (2.00, 0.20, 2.50, 12.00)),
    ("gemini-3-pro", (2.00, 0.20, 2.50, 12.00)),
    ("gemini-2.5-pro", (1.25, 0.125, 1.56, 10.00)),
    ("gemini-2.5-flash", (0.30, 0.03, 0.375, 2.50)),
    ("gemini-3-flash", (0.30, 0.03, 0.375, 2.50)),
    ("claude-opus", (5.00, 0.50, 6.25, 25.00)),
    ("claude-sonnet", (3.00, 0.30, 3.75, 15.00)),
    ("claude-haiku", (0.80, 0.08, 1.00, 4.00)),
    ("gpt-5", (1.75, 0.175, 2.20, 14.00)),
    ("gpt-4o", (2.50, 1.25, 2.50, 10.00)),
    ("deepseek", (0.28, 0.028, 0.28, 0.42)),
]
DEFAULT_PRICING = (1.25, 0.125, 1.56, 10.00)

_RE_PARENS = re.compile(r"\s*\([^)]*\)\s*")
_RE_NON_SLUG = re.compile(r"[^a-z0-9.\-]+")


def normalize_model_name(model_short: str, model_label: str = "") -> str:
    s = (model_short or "").strip()
    if s:
        s_low = s.lower()
        # If model_short accidentally holds display label like "Gemini 4 Hydrogen (High)"
        if " " not in s_low and "(" not in s_low:
            # Strip trailing effort suffix like -high / -low / -medium / -xhigh if desired?
            # Keep official short name consistent with gen_metadata field 19 (e.g. gemini-4-hydrogen)
            return s_low
        s = s_low
    else:
        s = (model_label or "").strip().lower()
    if not s:
        return "unknown"
    s = _RE_PARENS.sub("", s).strip()
    s = _RE_NON_SLUG.sub("-", s).strip("-")
    return s or "unknown"


def estimate_cost_usd(
    model: str,
    input_uncached: int,
    cache_read: int,
    cache_write: int,
    output: int,
) -> float:
    m = (model or "").lower()
    rates = DEFAULT_PRICING
    for prefix, r in MODEL_PRICING_PER_1M:
        if prefix in m:
            rates = r
            break
    in_r, cr_r, cw_r, out_r = rates
    cost = (
        max(0, input_uncached) * in_r
        + max(0, cache_read) * cr_r
        + max(0, cache_write) * cw_r
        + max(0, output) * out_r
    ) / 1_000_000.0
    return round(cost, 6)


def _pb_iter(buf: bytes):
    """Minimal safe protobuf wire-format iterator (zero dependencies)."""
    i = 0
    n = len(buf)
    while i < n:
        key = 0
        shift = 0
        while i < n and shift < 64:
            b = buf[i]
            i += 1
            key |= (b & 0x7F) << shift
            if not (b & 0x80):
                break
            shift += 7
        else:
            return
        field_num = key >> 3
        wire_type = key & 7
        if field_num == 0:
            return
        if wire_type == 0:
            val = 0
            shift = 0
            while i < n and shift < 70:
                b = buf[i]
                i += 1
                val |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
            else:
                return
            yield field_num, 0, val
        elif wire_type == 1:
            if i + 8 > n:
                return
            yield field_num, 1, buf[i : i + 8]
            i += 8
        elif wire_type == 2:
            ln = 0
            shift = 0
            while i < n and shift < 35:
                b = buf[i]
                i += 1
                ln |= (b & 0x7F) << shift
                if not (b & 0x80):
                    break
                shift += 7
            else:
                return
            if ln < 0 or i + ln > n:
                return
            yield field_num, 2, buf[i : i + ln]
            i += ln
        elif wire_type == 5:
            if i + 4 > n:
                return
            yield field_num, 5, buf[i : i + 4]
            i += 4
        else:
            return


def _parse_proto_ts_or_dur(raw: bytes) -> float:
    sec = 0
    nanos = 0
    for f, wt, v in _pb_iter(raw):
        if wt == 0:
            if f == 1:
                sec = v
            elif f == 2:
                nanos = v
    # Handle signed two's complement negatives safely (ignore negative durations)
    if sec >= (1 << 63):
        return 0.0
    if nanos >= (1 << 63):
        nanos = 0
    return float(sec) + float(nanos) / 1e9


def _parse_usage_msg(raw: bytes) -> dict[str, Any]:
    out = {
        "input_uncached": 0,
        "output": 0,
        "cache_write": 0,
        "cache_read": 0,
        "thinking": 0,
        "response": 0,
        "rid": "",
    }
    for f, wt, v in _pb_iter(raw):
        if wt == 0:
            if f == 2:
                out["input_uncached"] = int(v)
            elif f == 3:
                out["output"] = int(v)
            elif f == 4:
                out["cache_write"] = int(v)
            elif f == 5:
                out["cache_read"] = int(v)
            elif f == 9:
                out["thinking"] = int(v)
            elif f == 10:
                out["response"] = int(v)
        elif wt == 2 and f == 7:
            out["rid"] = v.decode("utf-8", errors="ignore")
    return out


def _stat_pair(db_path: str) -> tuple[int, int, int, int]:
    """Return (db_mtime_ns, db_size, wal_mtime_ns, wal_size) for WAL-aware caching."""
    try:
        st = os.stat(db_path)
        db_m, db_s = st.st_mtime_ns, st.st_size
    except OSError:
        return (0, 0, 0, 0)
    wal_m, wal_s = 0, 0
    try:
        wst = os.stat(db_path + "-wal")
        wal_m, wal_s = wst.st_mtime_ns, wst.st_size
    except OSError:
        pass
    return (db_m, db_s, wal_m, wal_s)


def _clean_title(text: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    # Strip noisy agent system wrappers if they leaked into summary title
    s = re.sub(r"\s+", " ", s)
    if len(s) > 90:
        s = s[:90].rstrip() + "…"
    return s


class LocalUsageStore:
    """Thread-safe incremental scanner for a single node's Antigravity CLI databases."""

    def __init__(self, agy_cli_dir: str, node_id: str, node_label: str) -> None:
        self.agy_cli_dir = agy_cli_dir
        self.node_id = node_id
        self.node_label = node_label
        self._lock = threading.Lock()
        # db_path -> (stat_sig, list[dict])
        self._db_cache: dict[str, tuple[tuple[int, int, int, int], list[dict[str, Any]]]] = {}
        self._summary_sig: tuple[int, int, int, int] = (0, 0, 0, 0)
        self._summary_titles: dict[str, str] = {}

    def _refresh_titles_locked(self) -> dict[str, str]:
        db_path = os.path.join(self.agy_cli_dir, "conversation_summaries.db")
        sig = _stat_pair(db_path)
        if sig == (0, 0, 0, 0):
            return self._summary_titles
        if sig == self._summary_sig and self._summary_titles:
            return self._summary_titles
        titles: dict[str, str] = {}
        con = None
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.35)
            for cid, title, preview in con.execute(
                "SELECT conversation_id, title, preview FROM conversation_summaries"
            ):
                t = _clean_title(title) or _clean_title(preview)
                if cid and t:
                    titles[str(cid)] = t
            self._summary_titles = titles
            self._summary_sig = sig
        except Exception:
            pass
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
        return self._summary_titles

    def _parse_single_db(self, db_path: str) -> list[dict[str, Any]]:
        cascade_id = os.path.splitext(os.path.basename(db_path))[0]
        records: list[dict[str, Any]] = []
        con = None
        try:
            con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=0.35)
            # Check tables exist
            tbls = {
                r[0]
                for r in con.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            if "gen_metadata" not in tbls:
                return []

            step_by_rid: dict[str, tuple[float, float, float, int, int]] = {}
            step_ordered: list[tuple[float, float, float, int, int]] = []
            if "steps" in tbls:
                for sidx, status, meta in con.execute(
                    "SELECT idx, status, metadata FROM steps WHERE step_type=15 ORDER BY idx"
                ).fetchall():
                    if not meta:
                        continue
                    created = first_tok = done = 0.0
                    rid = ""
                    for f, wt, v in _pb_iter(meta):
                        if wt == 2:
                            if f == 1:
                                created = _parse_proto_ts_or_dur(v)
                            elif f == 6:
                                first_tok = _parse_proto_ts_or_dur(v)
                            elif f == 7:
                                done = _parse_proto_ts_or_dur(v)
                            elif f == 9:
                                u = _parse_usage_msg(v)
                                rid = u["rid"]
                    info = (created, first_tok, done, int(status or 0), int(sidx or 0))
                    if rid:
                        step_by_rid[rid] = info
                    step_ordered.append(info)

            fallback_mtime = 0.0
            try:
                fallback_mtime = os.path.getmtime(db_path)
            except OSError:
                fallback_mtime = time.time()

            last_good_ts = step_ordered[0][0] if step_ordered and step_ordered[0][0] > 0 else fallback_mtime

            for gidx, data in con.execute(
                "SELECT idx, data FROM gen_metadata ORDER BY idx"
            ).fetchall():
                if not data:
                    continue
                f1 = None
                for f, wt, v in _pb_iter(data):
                    if f == 1 and wt == 2:
                        f1 = v
                        break
                if not f1:
                    continue

                model_short = ""
                model_label = ""
                ttft_s = 0.0
                gen_s = 0.0
                usage = None
                for f, wt, v in _pb_iter(f1):
                    if wt == 2:
                        if f == 19:
                            model_short = v.decode("utf-8", errors="ignore")
                        elif f == 21:
                            model_label = v.decode("utf-8", errors="ignore")
                        elif f == 4:
                            usage = _parse_usage_msg(v)
                        elif f == 11:
                            ttft_s = _parse_proto_ts_or_dur(v)
                        elif f == 12:
                            gen_s = _parse_proto_ts_or_dur(v)
                if not usage:
                    continue

                rid = usage["rid"]
                step_info = step_by_rid.get(rid) if rid else None
                if step_info is None and gidx is not None and 0 <= int(gidx) < len(step_ordered):
                    cand = step_ordered[int(gidx)]
                    if cand[0] > 0:
                        step_info = cand

                status_code = 3
                created_ts = last_good_ts
                if step_info is not None:
                    s_created, s_first, s_done, s_status, _ = step_info
                    if s_created > 0:
                        created_ts = s_created
                        last_good_ts = s_created
                    status_code = s_status
                    if ttft_s <= 0 and s_first > s_created > 0:
                        ttft_s = s_first - s_created
                    if gen_s <= 0 and s_done > s_first > 0:
                        gen_s = s_done - s_first
                    elif gen_s <= 0 and ttft_s <= 0 and s_done > s_created > 0:
                        gen_s = s_done - s_created

                in_uncached = usage["input_uncached"]
                cache_read = usage["cache_read"]
                cache_write = usage["cache_write"]
                output = usage["output"]
                thinking = usage["thinking"]
                response = usage["response"]
                input_total = in_uncached + cache_read + cache_write
                total_tokens = input_total + output
                if total_tokens <= 0 and status_code == 3:
                    continue

                model_norm = normalize_model_name(model_short, model_label)
                ttft_ms = int(round(max(0.0, ttft_s) * 1000))
                gen_ms = int(round(max(0.0, gen_s) * 1000))
                dur_ms = ttft_ms + gen_ms

                tps = 0.0
                if output > 0 and gen_s >= 0.05:
                    cand_tps = output / gen_s
                    if 0.0 < cand_tps <= 5000.0:
                        tps = round(cand_tps, 1)

                # Step status: 3 = DONE (success), 6/7/etc = error/cancelled
                req_status = "ok" if status_code in (0, 3) else "error"
                cost_usd = estimate_cost_usd(
                    model_norm, in_uncached, cache_read, cache_write, output
                )

                records.append(
                    {
                        "id": rid or f"{cascade_id[:8]}-{gidx}",
                        "ts": round(created_ts, 3),
                        "node": self.node_id,
                        "node_label": self.node_label,
                        "cascade_id": cascade_id,
                        "model": model_norm,
                        "model_label": model_label or model_norm,
                        "input_uncached": in_uncached,
                        "cache_read": cache_read,
                        "cache_write": cache_write,
                        "input_total": input_total,
                        "output": output,
                        "thinking": thinking,
                        "response": response,
                        "total_tokens": total_tokens,
                        "ttft_ms": ttft_ms,
                        "gen_ms": gen_ms,
                        "duration_ms": dur_ms,
                        "tps": tps,
                        "cost_usd": cost_usd,
                        "status": req_status,
                    }
                )
        except Exception:
            return []
        finally:
            if con is not None:
                try:
                    con.close()
                except Exception:
                    pass
        return records

    def collect(self) -> list[dict[str, Any]]:
        conv_dir = os.path.join(self.agy_cli_dir, "conversations")
        if not os.path.isdir(conv_dir):
            return []
        db_paths = glob.glob(os.path.join(conv_dir, "*.db"))
        live_set = set(db_paths)

        with self._lock:
            titles = self._refresh_titles_locked()
            # Drop deleted dbs
            for stale in list(self._db_cache.keys()):
                if stale not in live_set:
                    self._db_cache.pop(stale, None)

            all_recs: list[dict[str, Any]] = []
            for p in db_paths:
                sig = _stat_pair(p)
                if sig == (0, 0, 0, 0):
                    continue
                cached = self._db_cache.get(p)
                if cached is not None and cached[0] == sig:
                    recs = cached[1]
                else:
                    recs = self._parse_single_db(p)
                    # Only overwrite cache if parse succeeded or file had no cache yet
                    if recs or cached is None:
                        self._db_cache[p] = (sig, recs)
                    else:
                        recs = cached[1]
                for r in recs:
                    cid = r["cascade_id"]
                    t = titles.get(cid, "")
                    if r.get("title") != t:
                        r = dict(r)
                        r["title"] = t
                    all_recs.append(r)
            return all_recs


def _tz_from_offset_min(tz_offset_min: int) -> _dt.timezone:
    """JS getTimezoneOffset() returns UTC - local in minutes (e.g., -480 for UTC+8)."""
    clamped = max(-840, min(840, int(tz_offset_min)))
    return _dt.timezone(_dt.timedelta(minutes=-clamped))


def _range_window(range_key: str, now_ts: float, tz: _dt.timezone) -> tuple[float, str]:
    """Return (start_ts, bucket_mode: 'hour'|'day')."""
    rk = (range_key or "today").strip().lower()
    now_dt = _dt.datetime.fromtimestamp(now_ts, tz=tz)
    if rk == "today":
        start_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
        return start_dt.timestamp(), "hour"
    if rk == "24h":
        return now_ts - 86400.0, "hour"
    if rk == "7d":
        start_dt = (now_dt - _dt.timedelta(days=6)).replace(hour=0, minute=0, second=0, microsecond=0)
        return start_dt.timestamp(), "day"
    if rk == "30d":
        start_dt = (now_dt - _dt.timedelta(days=29)).replace(hour=0, minute=0, second=0, microsecond=0)
        return start_dt.timestamp(), "day"
    if rk == "all":
        return 0.0, "day"
    start_dt = now_dt.replace(hour=0, minute=0, second=0, microsecond=0)
    return start_dt.timestamp(), "hour"


def _compute_stats(recs: list[dict[str, Any]]) -> dict[str, Any]:
    total_in_uncached = 0
    total_cr = 0
    total_cw = 0
    total_in = 0
    total_out = 0
    total_thinking = 0
    total_response = 0
    total_tokens = 0
    total_cost = 0.0
    ok_cnt = 0
    err_cnt = 0
    sessions: set[str] = set()
    ttfts: list[int] = []
    durs: list[int] = []
    timed_out_tok = 0
    timed_gen_s = 0.0
    timed_cnt = 0

    for r in recs:
        total_in_uncached += int(r.get("input_uncached") or 0)
        total_cr += int(r.get("cache_read") or 0)
        total_cw += int(r.get("cache_write") or 0)
        total_in += int(r.get("input_total") or 0)
        out_t = int(r.get("output") or 0)
        total_out += out_t
        total_thinking += int(r.get("thinking") or 0)
        total_response += int(r.get("response") or 0)
        total_tokens += int(r.get("total_tokens") or 0)
        total_cost += float(r.get("cost_usd") or 0.0)
        if r.get("status") == "ok":
            ok_cnt += 1
        else:
            err_cnt += 1
        cid = r.get("cascade_id")
        if cid:
            sessions.add(str(cid))
        ttft = int(r.get("ttft_ms") or 0)
        dur = int(r.get("duration_ms") or 0)
        gen_ms = int(r.get("gen_ms") or 0)
        if ttft > 0:
            ttfts.append(ttft)
        if dur > 0:
            durs.append(dur)
        if out_t > 0 and gen_ms >= 50 and float(r.get("tps") or 0) > 0:
            timed_out_tok += out_t
            timed_gen_s += gen_ms / 1000.0
            timed_cnt += 1

    req_cnt = len(recs)
    cache_hit_rate = round((total_cr / total_in) * 100.0, 2) if total_in > 0 else 0.0
    if req_cnt > 0:
        raw_sr = (ok_cnt / req_cnt) * 100.0
        success_rate = 99.9 if (err_cnt > 0 and round(raw_sr, 1) >= 100.0) else round(raw_sr, 2)
    else:
        success_rate = 100.0
    avg_tps = round(timed_out_tok / timed_gen_s, 1) if timed_gen_s > 0 else 0.0
    median_ttft_ms = int(round(statistics.median(ttfts))) if ttfts else 0
    avg_dur_ms = int(round(sum(durs) / len(durs))) if durs else 0

    return {
        "total_tokens": total_tokens,
        "input_uncached": total_in_uncached,
        "cache_read": total_cr,
        "cache_write": total_cw,
        "input_total": total_in,
        "output": total_out,
        "thinking": total_thinking,
        "response": total_response,
        "requests": req_cnt,
        "ok_requests": ok_cnt,
        "err_requests": err_cnt,
        "success_rate": success_rate,
        "sessions": len(sessions),
        "cost_usd": round(total_cost, 4),
        "cache_hit_rate": cache_hit_rate,
        "avg_tps": avg_tps,
        "timed_requests": timed_cnt,
        "median_ttft_ms": median_ttft_ms,
        "avg_duration_ms": avg_dur_ms,
    }


def aggregate_usage(
    all_records: list[dict[str, Any]],
    *,
    range_key: str = "today",
    tz_offset_min: int = -480,
    node_filter: str = "all",
    model_filter: str = "all",
    status_filter: str = "all",
    query: str = "",
    date_filter: str = "",
    limit: int = 100,
    offset: int = 0,
    allow_large: bool = False,
    now_ts: float | None = None,
    usd_cny_rate: float = 7.25,
) -> dict[str, Any]:
    now = time.time() if now_ts is None else float(now_ts)
    tz = _tz_from_offset_min(tz_offset_min)
    start_ts, bucket_mode = _range_window(range_key, now, tz)

    nf = (node_filter or "all").strip()
    mf = (model_filter or "all").strip().lower()
    sf = (status_filter or "all").strip().lower()
    qf = (query or "").strip().lower()
    df = (date_filter or "").strip()

    # Collect available filter dropdown options across ALL records
    all_models_set: set[str] = set()
    node_meta: dict[str, str] = {}
    for r in all_records:
        m = str(r.get("model") or "unknown")
        all_models_set.add(m)
        nid = str(r.get("node") or "main")
        if nid not in node_meta:
            node_meta[nid] = str(r.get("node_label") or nid)

    def _matches_facets(r: dict[str, Any]) -> bool:
        if nf and nf != "all" and str(r.get("node") or "") != nf:
            return False
        if mf and mf != "all" and str(r.get("model") or "").lower() != mf:
            return False
        if sf == "ok" and r.get("status") != "ok":
            return False
        if sf == "error" and r.get("status") == "ok":
            return False
        if qf:
            hay = (
                f"{r.get('model','')} {r.get('model_label','')} "
                f"{r.get('title','')} {r.get('cascade_id','')} {r.get('node_label','')}"
            ).lower()
            if qf not in hay:
                return False
        return True

    # 1. Heatmap: always last 365 days respecting node/model/status/query filters
    today_dt = _dt.datetime.fromtimestamp(now, tz=tz).date()
    heatmap_start = today_dt - _dt.timedelta(days=364)
    hm_buckets: dict[str, dict[str, Any]] = {}

    # 2. Time-window filtered records
    filtered: list[dict[str, Any]] = []
    for r in all_records:
        if not _matches_facets(r):
            continue
        ts = float(r.get("ts") or 0.0)
        dt = _dt.datetime.fromtimestamp(ts, tz=tz)
        d_str = dt.strftime("%Y-%m-%d")
        if dt.date() >= heatmap_start:
            hb = hm_buckets.get(d_str)
            if hb is None:
                hb = {"date": d_str, "tokens": 0, "requests": 0, "cost_usd": 0.0}
                hm_buckets[d_str] = hb
            hb["tokens"] += int(r.get("total_tokens") or 0)
            hb["requests"] += 1
            hb["cost_usd"] += float(r.get("cost_usd") or 0.0)

        if df:
            if d_str != df:
                continue
        elif ts < start_ts:
            continue
        filtered.append(r)

    if df:
        bucket_mode = "hour"

    # Sort newest first
    filtered.sort(key=lambda x: float(x.get("ts") or 0.0), reverse=True)

    summary = _compute_stats(filtered)

    # 3. Grouping by model & by node
    by_model_map: dict[str, list[dict[str, Any]]] = {}
    by_node_map: dict[str, list[dict[str, Any]]] = {}
    for r in filtered:
        m = str(r.get("model") or "unknown")
        by_model_map.setdefault(m, []).append(r)
        nid = str(r.get("node") or "main")
        by_node_map.setdefault(nid, []).append(r)

    def _build_group_rows(gmap: dict[str, list[dict[str, Any]]], label_fn) -> list[dict[str, Any]]:
        rows = []
        tot_tok = summary["total_tokens"] or 1
        tot_req = summary["requests"] or 1
        tot_cost = summary["cost_usd"] or 1e-9
        for k, grp in gmap.items():
            st = _compute_stats(grp)
            st["key"] = k
            st["label"] = label_fn(k, grp)
            st["share_tokens"] = round((st["total_tokens"] / tot_tok) * 100.0, 1) if summary["total_tokens"] else 0.0
            st["share_requests"] = round((st["requests"] / tot_req) * 100.0, 1) if summary["requests"] else 0.0
            st["share_cost"] = round((st["cost_usd"] / tot_cost) * 100.0, 1) if summary["cost_usd"] else 0.0
            rows.append(st)
        rows.sort(key=lambda x: x["total_tokens"], reverse=True)
        return rows

    by_model = _build_group_rows(by_model_map, lambda k, _g: k)
    by_node = _build_group_rows(by_node_map, lambda k, _g: node_meta.get(k, k))

    # 4. Time series buckets
    now_dt = _dt.datetime.fromtimestamp(now, tz=tz)
    bucket_keys: list[tuple[str, str]] = []  # (key, display_label)
    if bucket_mode == "hour":
        if df:
            for h in range(24):
                bucket_keys.append((f"{df} {h:02d}", f"{h:02d}:00"))
        elif range_key == "24h":
            base_h = now_dt.replace(minute=0, second=0, microsecond=0) - _dt.timedelta(hours=23)
            for i in range(24):
                hdt = base_h + _dt.timedelta(hours=i)
                bucket_keys.append((hdt.strftime("%Y-%m-%d %H"), hdt.strftime("%H:00")))
        else:
            d0 = now_dt.strftime("%Y-%m-%d")
            for h in range(24):
                bucket_keys.append((f"{d0} {h:02d}", f"{h:02d}:00"))
    else:
        if range_key == "7d":
            days = 7
            start_d = today_dt - _dt.timedelta(days=days - 1)
        elif range_key == "30d":
            days = 30
            start_d = today_dt - _dt.timedelta(days=days - 1)
        else:
            if filtered:
                min_ts = min(float(r.get("ts") or now) for r in filtered)
                start_d = _dt.datetime.fromtimestamp(min_ts, tz=tz).date()
                days = max(7, min(365, (today_dt - start_d).days + 1))
                start_d = today_dt - _dt.timedelta(days=days - 1)
            else:
                days = 14
                start_d = today_dt - _dt.timedelta(days=days - 1)
        for i in range(days):
            dd = start_d + _dt.timedelta(days=i)
            bucket_keys.append((dd.strftime("%Y-%m-%d"), dd.strftime("%m-%d")))

    bucket_recs: dict[str, list[dict[str, Any]]] = {bk: [] for bk, _ in bucket_keys}
    for r in filtered:
        dt = _dt.datetime.fromtimestamp(float(r.get("ts") or 0.0), tz=tz)
        bk = dt.strftime("%Y-%m-%d %H") if bucket_mode == "hour" else dt.strftime("%Y-%m-%d")
        if bk in bucket_recs:
            bucket_recs[bk].append(r)

    series: list[dict[str, Any]] = []
    for bk, blabel in bucket_keys:
        brecs = bucket_recs.get(bk, [])
        bst = _compute_stats(brecs)
        bm_tok: dict[str, int] = {}
        bm_req: dict[str, int] = {}
        bm_cost: dict[str, float] = {}
        bn_tok: dict[str, int] = {}
        bn_req: dict[str, int] = {}
        bn_cost: dict[str, float] = {}
        for r in brecs:
            m = str(r.get("model") or "unknown")
            n = str(r.get("node") or "main")
            tok = int(r.get("total_tokens") or 0)
            c = float(r.get("cost_usd") or 0.0)
            bm_tok[m] = bm_tok.get(m, 0) + tok
            bm_req[m] = bm_req.get(m, 0) + 1
            bm_cost[m] = round(bm_cost.get(m, 0.0) + c, 5)
            bn_tok[n] = bn_tok.get(n, 0) + tok
            bn_req[n] = bn_req.get(n, 0) + 1
            bn_cost[n] = round(bn_cost.get(n, 0.0) + c, 5)
        series.append(
            {
                "key": bk,
                "label": blabel,
                "total_tokens": bst["total_tokens"],
                "requests": bst["requests"],
                "cost_usd": bst["cost_usd"],
                "avg_tps": bst["avg_tps"],
                "median_ttft_ms": bst["median_ttft_ms"],
                "cache_hit_rate": bst["cache_hit_rate"],
                "by_model_tokens": bm_tok,
                "by_model_requests": bm_req,
                "by_model_cost": bm_cost,
                "by_node_tokens": bn_tok,
                "by_node_requests": bn_req,
                "by_node_cost": bn_cost,
            }
        )

    heatmap_list = sorted(hm_buckets.values(), key=lambda x: x["date"])
    for h in heatmap_list:
        h["cost_usd"] = round(float(h["cost_usd"]), 4)

    max_lim = 100000 if allow_large else 500
    safe_limit = max(1, min(max_lim, int(limit)))
    safe_offset = max(0, int(offset))
    page_records = []
    for r in filtered[safe_offset : safe_offset + safe_limit]:
        it = int(r.get("input_total") or 0)
        cr = int(r.get("cache_read") or 0)
        item = dict(r)
        item["cache_hit_rate"] = round((cr / it) * 100.0, 2) if it > 0 else 0.0
        page_records.append(item)

    return {
        "range": range_key,
        "date_filter": df,
        "bucket_mode": bucket_mode,
        "usd_cny_rate": usd_cny_rate,
        "generated_at": round(now, 3),
        "summary": summary,
        "series": series,
        "by_model": by_model,
        "by_node": by_node,
        "heatmap": heatmap_list,
        "models": sorted(all_models_set),
        "nodes": [{"id": k, "label": v} for k, v in node_meta.items()],
        "total_matched": len(filtered),
        "offset": safe_offset,
        "limit": safe_limit,
        "records": page_records,
    }


def export_records_csv(
    records: list[dict[str, Any]],
    *,
    tz_offset_min: int = -480,
    usd_cny_rate: float = 7.25,
) -> bytes:
    tz = _tz_from_offset_min(tz_offset_min)
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "时间",
            "节点",
            "模型",
            "会话ID",
            "任务摘要",
            "总输入Token",
            "新增输入Token",
            "缓存命中Token",
            "输出Token",
            "思考Token",
            "正文Token",
            "缓存命中率(%)",
            "估算费用(USD)",
            "估算费用(CNY)",
            "首字耗时(ms)",
            "总耗时(ms)",
            "输出速度(token/s)",
            "状态",
        ]
    )
    for r in records:
        dt = _dt.datetime.fromtimestamp(float(r.get("ts") or 0.0), tz=tz)
        it = int(r.get("input_total") or 0)
        cr = int(r.get("cache_read") or 0)
        hit = round((cr / it) * 100.0, 2) if it > 0 else 0.0
        usd = float(r.get("cost_usd") or 0.0)
        writer.writerow(
            [
                dt.strftime("%Y-%m-%d %H:%M:%S"),
                r.get("node_label") or r.get("node") or "",
                r.get("model") or "",
                r.get("cascade_id") or "",
                r.get("title") or "",
                it,
                int(r.get("input_uncached") or 0),
                cr,
                int(r.get("output") or 0),
                int(r.get("thinking") or 0),
                int(r.get("response") or 0),
                hit,
                f"{usd:.5f}",
                f"{usd * usd_cny_rate:.4f}",
                int(r.get("ttft_ms") or 0),
                int(r.get("duration_ms") or 0),
                r.get("tps") or 0,
                "成功" if r.get("status") == "ok" else "失败",
            ]
        )
    # UTF-8 BOM for clean Excel opening on Windows
    return ("\ufeff" + buf.getvalue()).encode("utf-8")
