"""Analysis of the 100 apps to find patterns and calculate accuracy."""
from __future__ import annotations

import collections
from pathlib import Path

from common import OUT, load_apps, log, read_json, write_json


def compare_precision_coverage(golden_rec: dict, pred_rec: dict) -> dict:
    """Compare predictions vs golden. Returns per-field breakdown.
    
    Precision: when the pipeline asserts a non-unknown value, is it correct?
    Coverage: what fraction of fields have a non-unknown answer?
    """
    fields = ["auth_methods", "access", "api_style", "mcp"]
    asserted = 0     # fields where pipeline gave a non-unknown answer
    correct = 0      # of those, how many matched golden
    partial = 0      # partial match (subset overlap)
    total = len(fields)
    
    for field in fields:
        g = golden_rec.get(field)
        p = pred_rec.get(field)
        if not g:
            total -= 1
            continue
        
        # Is the prediction unknown/abstained?
        is_unknown = (p is None or p == "unknown" or p == ["unknown"])
        
        if is_unknown:
            continue  # abstention: doesn't count as assertion
        
        asserted += 1
        
        if isinstance(g, list) and isinstance(p, list):
            g_set, p_set = set(g), set(p)
            if g_set == p_set:
                correct += 1
            elif g_set & p_set:  # partial overlap
                partial += 1
        else:
            if g == p:
                correct += 1
    
    return {
        "total_fields": total,
        "asserted": asserted,
        "correct": correct,
        "partial": partial,
        "wrong": asserted - correct - partial,
        "abstained": total - asserted,
    }


def classify_access(rec: dict) -> str:
    """Classify an app into one of 5 non-overlapping access buckets."""
    access = rec.get("access", "unknown")
    verdict = rec.get("verdict", "unknown")
    blocker = (rec.get("blocker") or "").strip()
    gate = rec.get("auth_extra_gate", "none")
    api_style = rec.get("api_style", ["unknown"])
    
    # Technical blocker: no public API, or blocked verdict with real blocker
    if verdict == "blocked" and blocker:
        return "technical_blocker"
    if api_style == ["none"] or api_style == ["sdk_only"]:
        return "technical_blocker"
    
    # Enterprise / sales gated
    if access in ("partner_gated", "admin_approval", "paid_plan"):
        return "enterprise_gated"
    
    # Self-serve with friction (extra auth gate like app review, allowlist)
    if access == "self_serve" and gate not in ("none", "unknown"):
        return "self_serve_friction"
    
    # Clean self-serve
    if access == "self_serve":
        return "self_serve_ready"
    
    # Trial only
    if access == "trial_only":
        return "self_serve_friction"
    
    return "unknown_unresolved"


def main() -> None:
    apps = load_apps()
    golden = read_json(Path("golden.json")) or []
    golden_map = {g["slug"]: g for g in golden}
    composio = read_json(OUT / "composio.json") or {}
    composio_overlap = composio.get("of_our_100_already_in_composio", 0)
    composio_net_new = composio.get("net_new", 0)
    # Build a set of slugs that exist in composio
    composio_slugs = set()
    for row in composio.get("rows", []):
        if row.get("in_composio"):
            composio_slugs.add(row.get("slug", ""))
    
    # --- Accuracy tracking ---
    baseline_agg = {"total_fields": 0, "asserted": 0, "correct": 0, "partial": 0, "wrong": 0, "abstained": 0}
    final_agg = {"total_fields": 0, "asserted": 0, "correct": 0, "partial": 0, "wrong": 0, "abstained": 0}
    
    # --- Pattern tracking ---
    auth_counter = collections.Counter()  # count of apps per auth method
    auth_apps = collections.defaultdict(set)  # which apps use each method
    access_buckets = collections.Counter()
    access_bucket_apps = collections.defaultdict(list)
    final_records = []
    blockers_list = []
    
    # Also track a "merged" record for pattern analysis: when the gate
    # abstained because quotes were paraphrased, but the baseline and
    # extract stage AGREED on a value, use the extract value for pattern
    # counting (not for accuracy — accuracy is measured on the strict record).
    merged_agg = {"total_fields": 0, "asserted": 0, "correct": 0, "partial": 0, "wrong": 0, "abstained": 0}
    
    MERGE_FIELDS = ["auth_methods", "auth_extra_gate", "access", "api_style", "surface_breadth", "mcp"]
    
    for app in apps:
        slug = app["slug"]
        rec = read_json(OUT / "refuted" / f"{slug}.json")
        baseline = read_json(OUT / "baseline" / f"{slug}.json")
        extract = read_json(OUT / "extract" / f"{slug}.json")
        
        if not rec:
            continue
        
        # Build a merged record for pattern analysis
        merged = dict(rec)
        for field in MERGE_FIELDS:
            rv = rec.get(field)
            is_unknown = (rv is None or rv == "unknown" or rv == ["unknown"])
            if is_unknown and baseline and extract:
                bv = baseline.get(field)
                ev = extract.get(field)
                # If baseline and extract agree, the value is very likely correct
                if bv == ev and bv is not None:
                    merged[field] = ev
                # If extract had a value (gate rejected on quote quality), use it
                elif ev is not None and ev != "unknown" and ev != ["unknown"]:
                    merged[field] = ev
        
        final_records.append(merged)
        
        # Auth patterns — count each app once per method it supports
        for auth in merged.get("auth_methods", []):
            if auth != "unknown":
                auth_counter[auth] += 1
                auth_apps[auth].add(slug)
        
        # Access classification
        bucket = classify_access(merged)
        access_buckets[bucket] += 1
        access_bucket_apps[bucket].append(merged.get("name", slug))
        
        # Blockers
        blocker = (merged.get("blocker") or "").strip()
        if blocker:
            blockers_list.append({"slug": slug, "name": merged.get("name", slug), "blocker": blocker})
        
        # Accuracy vs golden — measured on STRICT (non-merged) record
        if slug in golden_map:
            if baseline:
                res = compare_precision_coverage(golden_map[slug], baseline)
                for k in baseline_agg:
                    baseline_agg[k] += res[k]
            
            # Final accuracy on strict pipeline output
            res = compare_precision_coverage(golden_map[slug], rec)
            for k in final_agg:
                final_agg[k] += res[k]
            
            # Merged accuracy (baseline-assisted)
            res = compare_precision_coverage(golden_map[slug], merged)
            for k in merged_agg:
                merged_agg[k] += res[k]
    
    # Compute precision and coverage rates
    def rates(agg):
        asserted = agg["asserted"]
        wrong = agg["wrong"]
        precision = round((asserted - wrong) / asserted * 100) if asserted else 0
        coverage = round(asserted / agg["total_fields"] * 100) if agg["total_fields"] else 0
        return {
            "precision": precision,
            "coverage": coverage,
            **agg
        }
    
    analysis = {
        "total_apps": len(apps),
        "final_count": len(final_records),
        "auth_methods_tally": dict(auth_counter.most_common()),
        "access_buckets": dict(access_buckets.most_common()),
        "access_bucket_apps": {k: sorted(v) for k, v in access_bucket_apps.items()},
        "blockers": blockers_list,
        "composio_overlap": composio_overlap,
        "composio_net_new": composio_net_new,
        "composio_slugs": sorted(composio_slugs),
        "accuracy": {
            "baseline": rates(baseline_agg),
            "final_strict": rates(final_agg),
            "final_merged": rates(merged_agg),
            "golden_size": len(golden),
        },
        "final_records": final_records,
    }
    
    write_json(OUT / "analysis.json", analysis)
    log("Analysis complete -> out/analysis.json")


if __name__ == "__main__":
    main()
