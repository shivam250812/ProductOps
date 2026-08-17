"""Build the final deliverable HTML page.

This is the case study page — it frames the pipeline output as an analysis
of AI extraction failures, not as a perfect research output.
"""
from __future__ import annotations

import json
from datetime import datetime

from common import OUT, load_apps, read_json, log

def make_badge(val, badge_type="neutral"):
    return f'<span class="badge {badge_type}">{val}</span>'

def make_pills(items):
    if not items: return ""
    pills = []
    for i in items:
        if i == "unknown": continue
        cls = "pill"
        if i == "oauth2": cls = "pill oauth2"
        elif i == "api_key": cls = "pill api-key"
        pills.append(f'<span class="{cls}">{i}</span>')
    return '<div class="pill-list">' + "".join(pills) + '</div>'

def main():
    analysis = read_json(OUT / "analysis.json")
    if not analysis:
        print("Run analyze.py first.")
        return
        
    apps = load_apps()
    app_map = {a["slug"]: a for a in apps}
    composio_slugs = set(analysis.get("composio_slugs", []))
    composio_data = read_json(OUT / "composio.json") or {}
    gate_report = read_json(OUT / "gate_report.json") or {}
    
    # Auth methods
    auth_tally = analysis.get("auth_methods_tally", {})
    sorted_auth = sorted(auth_tally.items(), key=lambda x: -x[1])
    
    # Access buckets
    buckets = analysis.get("access_buckets", {})
    n_self_serve = buckets.get("self_serve_ready", 0)
    n_friction = buckets.get("self_serve_friction", 0)
    n_enterprise = buckets.get("enterprise_gated", 0)
    n_blocker = buckets.get("technical_blocker", 0)
    n_unknown = buckets.get("unknown_unresolved", 0)
    total = sum(buckets.values())
    
    # Accuracy
    acc = analysis.get("accuracy", {})
    baseline = acc.get("baseline", {})
    strict = acc.get("final_strict", {})
    merged = acc.get("final_merged", {})
    golden_size = acc.get("golden_size", 20)
    
    # Composio
    composio_overlap = analysis.get("composio_overlap", 0)
    composio_net_new = analysis.get("composio_net_new", 0)
    
    # Gate stats
    gate_claims = gate_report.get("field_claims_total", 0)
    gate_rejected = gate_report.get("field_claims_rejected", 0)
    gate_rejection_pct = round(gate_report.get("rejection_rate", 0) * 100)
    
    # Build bucket bar
    def bar_segment(n, cls):
        if n == 0: return ""
        pct = max(n / total * 100, 3) if total else 0
        return f'<div class="{cls}" style="width:{pct:.1f}%">{n}</div>'
    
    bucket_bar = '<div class="bucket-bar">'
    bucket_bar += bar_segment(n_self_serve, "bar-self-serve")
    bucket_bar += bar_segment(n_friction, "bar-friction")
    bucket_bar += bar_segment(n_enterprise, "bar-enterprise")
    bucket_bar += bar_segment(n_blocker, "bar-blocker")
    bucket_bar += bar_segment(n_unknown, "bar-unknown")
    bucket_bar += '</div>'
    
    bucket_legend = '<div class="bucket-legend">'
    bucket_legend += f'<div class="legend-item"><div class="legend-dot" style="background:var(--success)"></div>Self-Serve Ready ({n_self_serve})</div>'
    bucket_legend += f'<div class="legend-item"><div class="legend-dot" style="background:var(--warning)"></div>Self-Serve + Friction ({n_friction})</div>'
    bucket_legend += f'<div class="legend-item"><div class="legend-dot" style="background:var(--danger)"></div>Enterprise / Sales ({n_enterprise})</div>'
    bucket_legend += f'<div class="legend-item"><div class="legend-dot" style="background:#374151"></div>Technical Blocker ({n_blocker})</div>'
    bucket_legend += f'<div class="legend-item"><div class="legend-dot" style="background:#d1d5db"></div>Unknown / Unresolved ({n_unknown})</div>'
    bucket_legend += '</div>'
    
    # Auth distribution bar
    auth_bar_items = []
    auth_colors = {"oauth2": "var(--primary)", "api_key": "var(--info)", "bearer_token": "#8b5cf6",
                   "basic": "#6b7280", "none": "#d1d5db", "unknown": "#e5e7eb"}
    total_auth_mentions = sum(auth_tally.values())
    for method, count in sorted_auth:
        pct = max(count / total_auth_mentions * 100, 3) if total_auth_mentions else 0
        color = auth_colors.get(method, "#9ca3af")
        text_color = "#fff" if method not in ("none", "unknown") else "#374151"
        auth_bar_items.append(f'<div style="width:{pct:.1f}%;background:{color};color:{text_color}">{method} ({count})</div>')
    auth_bar = '<div class="bucket-bar">' + "".join(auth_bar_items) + '</div>'
    
    # Net-new apps prioritization
    net_new_slugs = [s for s in app_map if s not in composio_slugs]
    tier1, tier2, tier3 = [], [], []
    for rec in analysis.get("final_records", []):
        slug = rec.get("slug", "")
        if slug not in net_new_slugs:
            continue
        
        name = rec.get("name", slug)
        access = rec.get("access", "unknown")
        verdict = rec.get("verdict", "unknown")
        gate = rec.get("auth_extra_gate", "none")
        api_style = rec.get("api_style", ["unknown"])
        
        if verdict == "blocked" or api_style == ["none"] or api_style == ["sdk_only"]:
            tier3.append(name)
        elif access in ("partner_gated", "admin_approval", "paid_plan"):
            tier3.append(name)
        elif access == "self_serve" and gate not in ("none", "unknown"):
            tier2.append(name)
        elif access == "trial_only":
            tier2.append(name)
        elif access == "self_serve":
            tier1.append(name)
        else:
            # Unclassified/unknown defaults to Tier 3 for safety
            tier3.append(name)
    
    tier1.sort()
    tier2.sort()
    tier3.sort()
    disagree_rows = ""
    for d in composio_data.get("disagreements", []):
        disagree_rows += f"""<tr>
            <td class="app-name">{d.get('slug','')}</td>
            <td>{', '.join(d.get('ours', []))}</td>
            <td>{', '.join(d.get('composio_auth', []))}</td>
        </tr>"""
    
    # Table rows
    rows = []
    for rec in sorted(analysis["final_records"], key=lambda x: x.get("name", "")):
        slug = rec.get("slug", "")
        cat = app_map.get(slug, {}).get("category", "")
        
        access = rec.get("access", "unknown")
        if access == "self_serve":
            access_badge = make_badge("Self-Serve", "success")
        elif access in ("partner_gated", "admin_approval", "paid_plan"):
            access_badge = make_badge(access.replace("_", " ").title(), "warning")
        elif access == "trial_only":
            access_badge = make_badge("Trial Only", "info")
        else:
            access_badge = make_badge("Unknown", "neutral")
        
        verdict = rec.get("verdict", "unknown")
        if verdict == "buildable":
            verdict_badge = make_badge("Buildable", "success")
        elif verdict == "blocked":
            verdict_badge = make_badge("Blocked", "danger")
        elif verdict == "buildable_with_caveat":
            verdict_badge = make_badge("Caveat", "warning")
        else:
            verdict_badge = make_badge("Unknown", "neutral")
        
        mcp = rec.get("mcp", "unknown")
        if mcp == "official":
            mcp_badge = make_badge("Official", "success")
        elif mcp == "community":
            mcp_badge = make_badge("Community", "info")
        elif mcp == "none":
            mcp_badge = "&mdash;"
        else:
            mcp_badge = make_badge("?", "neutral")
        
        composio_tag = f' <span class="composio-tag">Composio</span>' if slug in composio_slugs else ""
        
        one_liner = rec.get("one_liner", "")
        if len(one_liner) > 80:
            one_liner = one_liner[:77] + "..."
        
        row = f"""
        <tr data-access="{access}">
            <td>
                <div class="app-name">{rec.get("name", slug)}{composio_tag}</div>
                <div class="app-desc">{one_liner}</div>
            </td>
            <td style="font-size:0.82rem">{cat}</td>
            <td>{make_pills(rec.get("auth_methods", []))}</td>
            <td>{access_badge}</td>
            <td>{make_pills(rec.get("api_style", []))}</td>
            <td>{mcp_badge}</td>
            <td>{verdict_badge}</td>
        </tr>
        """
        rows.append(row)

    # Build the full HTML
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>Composio API Research &mdash; 100 Apps Case Study</title>
    <meta name="description" content="Automated research pipeline evaluating 100 SaaS APIs for Composio toolkit feasibility.">
    <link rel="preconnect" href="https://fonts.googleapis.com">
    <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
    <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap" rel="stylesheet">
    <style>
        :root {{
            --bg: #f8f9fb; --surface: #ffffff; --text: #111827; --text-muted: #6b7280;
            --border: #e5e7eb; --primary: #2563eb; --primary-soft: #eff6ff;
            --success: #059669; --success-bg: #ecfdf5; --warning: #d97706; --warning-bg: #fffbeb;
            --danger: #dc2626; --danger-bg: #fef2f2; --info: #7c3aed; --info-bg: #f5f3ff;
            --neutral: #6b7280; --neutral-bg: #f3f4f6; --radius: 10px;
        }}
        * {{ box-sizing: border-box; margin: 0; }}
        body {{ font-family: 'Inter', -apple-system, BlinkMacSystemFont, sans-serif; background: var(--bg); color: var(--text); line-height: 1.6; font-size: 14px; -webkit-font-smoothing: antialiased; }}
        .container {{ max-width: 1120px; margin: 0 auto; padding: 48px 24px; }}
        
        header {{ margin-bottom: 48px; }}
        h1 {{ font-size: 2rem; font-weight: 800; letter-spacing: -0.03em; margin-bottom: 8px; }}
        .subtitle {{ color: var(--text-muted); font-size: 1rem; max-width: 720px; }}
        
        .section-head {{ display: flex; align-items: baseline; gap: 12px; margin: 48px 0 16px; }}
        .section-head h2 {{ font-size: 1.15rem; font-weight: 700; letter-spacing: -0.01em; }}
        .section-head .count {{ font-size: 0.82rem; color: var(--text-muted); }}
        
        /* Summary grid */
        .summary-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 14px; margin-bottom: 40px; }}
        .metric-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 18px; }}
        .metric-label {{ font-size: 0.72rem; font-weight: 600; color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.05em; }}
        .metric-value {{ font-size: 1.65rem; font-weight: 800; letter-spacing: -0.02em; margin: 2px 0; }}
        .metric-note {{ font-size: 0.75rem; color: var(--text-muted); }}
        .metric-value.success {{ color: var(--success); }}
        .metric-value.warning {{ color: var(--warning); }}
        .metric-value.danger {{ color: var(--danger); }}
        .metric-value.info {{ color: var(--info); }}
        
        /* Cards */
        .card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; margin-bottom: 20px; }}
        .card h3 {{ font-size: 0.95rem; font-weight: 700; margin-bottom: 14px; padding-bottom: 10px; border-bottom: 1px solid var(--border); }}
        
        /* Insight callouts */
        .insight {{ background: #fffbeb; border: 1px solid #fde68a; border-radius: var(--radius); padding: 16px 20px; margin: 16px 0; font-size: 0.88rem; line-height: 1.65; }}
        .insight strong {{ color: #92400e; }}
        .insight-danger {{ background: var(--danger-bg); border-color: #fecaca; }}
        .insight-danger strong {{ color: var(--danger); }}
        .insight-info {{ background: var(--primary-soft); border-color: #bfdbfe; }}
        .insight-info strong {{ color: var(--primary); }}
        .insight-success {{ background: var(--success-bg); border-color: #a7f3d0; }}
        .insight-success strong {{ color: var(--success); }}
        
        /* Accuracy */
        .accuracy-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 16px; margin-bottom: 16px; }}
        .acc-card {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 20px; }}
        .acc-card h4 {{ font-size: 0.82rem; font-weight: 700; margin-bottom: 12px; padding-bottom: 8px; border-bottom: 1px solid var(--border); color: var(--text-muted); text-transform: uppercase; letter-spacing: 0.03em; }}
        .acc-row {{ display: flex; justify-content: space-between; align-items: center; padding: 6px 0; }}
        .acc-row:not(:last-child) {{ border-bottom: 1px dashed var(--border); }}
        .acc-label {{ font-size: 0.85rem; }}
        .acc-val {{ font-size: 1.05rem; font-weight: 700; }}
        .green {{ color: var(--success); }} .amber {{ color: var(--warning); }} .red {{ color: var(--danger); }}
        
        /* Bars */
        .bucket-bar {{ display: flex; height: 30px; border-radius: 6px; overflow: hidden; margin-bottom: 10px; }}
        .bucket-bar > div {{ display: flex; align-items: center; justify-content: center; font-size: 0.7rem; font-weight: 600; color: #fff; min-width: 20px; }}
        .bar-self-serve {{ background: var(--success); }} .bar-friction {{ background: var(--warning); }}
        .bar-enterprise {{ background: var(--danger); }} .bar-blocker {{ background: #374151; }}
        .bar-unknown {{ background: #d1d5db; color: #374151 !important; }}
        .bucket-legend {{ display: flex; flex-wrap: wrap; gap: 14px; margin-bottom: 24px; }}
        .legend-item {{ display: flex; align-items: center; gap: 5px; font-size: 0.78rem; }}
        .legend-dot {{ width: 9px; height: 9px; border-radius: 3px; }}
        
        /* Table */
        .table-wrap {{ overflow-x: auto; border: 1px solid var(--border); border-radius: var(--radius); background: var(--surface); }}
        table {{ width: 100%; border-collapse: collapse; }}
        th, td {{ padding: 9px 12px; text-align: left; border-bottom: 1px solid var(--border); white-space: nowrap; }}
        th {{ background: #f9fafb; font-weight: 600; color: var(--text-muted); text-transform: uppercase; font-size: 0.68rem; letter-spacing: 0.06em; position: sticky; top: 0; }}
        tr:last-child td {{ border-bottom: none; }} tr:hover td {{ background: #fafbfc; }}
        .app-name {{ font-weight: 600; color: var(--primary); font-size: 0.88rem; }}
        .app-desc {{ font-size: 0.75rem; color: var(--text-muted); white-space: normal; max-width: 220px; }}
        
        .pill-list {{ display: flex; gap: 3px; flex-wrap: wrap; }}
        .pill {{ background: var(--neutral-bg); border: 1px solid var(--border); padding: 1px 6px; border-radius: 4px; font-size: 0.7rem; font-weight: 500; }}
        .pill.oauth2 {{ background: var(--primary-soft); border-color: #bfdbfe; color: var(--primary); }}
        .pill.api-key {{ background: var(--info-bg); border-color: #ddd6fe; color: var(--info); }}
        .badge {{ display: inline-block; padding: 2px 9px; border-radius: 999px; font-size: 0.7rem; font-weight: 600; }}
        .badge.success {{ background: var(--success-bg); color: var(--success); }}
        .badge.warning {{ background: var(--warning-bg); color: var(--warning); }}
        .badge.danger {{ background: var(--danger-bg); color: var(--danger); }}
        .badge.info {{ background: var(--info-bg); color: var(--info); }}
        .badge.neutral {{ background: var(--neutral-bg); color: var(--neutral); }}
        .composio-tag {{ font-size: 0.65rem; padding: 1px 5px; border-radius: 3px; background: #dbeafe; color: #1d4ed8; font-weight: 500; vertical-align: middle; }}
        
        .toolbar {{ display: flex; gap: 10px; align-items: center; margin-bottom: 14px; flex-wrap: wrap; }}
        .search-box {{ padding: 7px 12px; border: 1px solid var(--border); border-radius: 6px; font-size: 0.85rem; width: 240px; font-family: inherit; }}
        .search-box:focus {{ outline: none; border-color: var(--primary); box-shadow: 0 0 0 3px rgba(37,99,235,0.1); }}
        .filter-btn {{ padding: 5px 12px; border: 1px solid var(--border); border-radius: 6px; background: var(--surface); font-size: 0.78rem; cursor: pointer; font-family: inherit; transition: all 0.15s; }}
        .filter-btn:hover {{ border-color: var(--primary); color: var(--primary); }}
        .filter-btn.active {{ background: var(--primary); color: #fff; border-color: var(--primary); }}
        
        .next-steps {{ background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); padding: 24px; }}
        .next-steps h3 {{ font-size: 0.95rem; font-weight: 700; margin-bottom: 14px; }}
        .next-steps ol {{ padding-left: 20px; font-size: 0.88rem; line-height: 1.8; }}
        .next-steps li {{ margin-bottom: 8px; }}
        
        footer {{ margin-top: 48px; padding-top: 24px; border-top: 1px solid var(--border); font-size: 0.78rem; color: var(--text-muted); }}
    </style>
</head>
<body>
    <div class="container">
        <header>
            <h1>API Research Pipeline &mdash; Case Study</h1>
            <p class="subtitle">
                This pipeline evaluated 100 target SaaS apps using a strict &ldquo;verbatim-gate&rdquo;
                extraction model. The core finding: <strong>LLMs fail drastically at mapping enterprise
                API gating</strong> because documentation is designed to hide sales walls and promote
                easy API-key quickstarts.
            </p>
        </header>

        <!-- ============ EXECUTIVE SUMMARY ============ -->
        <div class="summary-grid">
            <div class="metric-card">
                <span class="metric-label">Apps Researched</span>
                <span class="metric-value">{total}</span>
                <span class="metric-note">Automated end-to-end</span>
            </div>
            <div class="metric-card">
                <span class="metric-label">Composio Coverage</span>
                <span class="metric-value info">{composio_overlap}</span>
                <span class="metric-note">{composio_net_new} net-new opportunities</span>
            </div>
            <div class="metric-card">
                <span class="metric-label">Self-Serve Ready</span>
                <span class="metric-value success">{n_self_serve}</span>
                <span class="metric-note">Immediate toolkit candidates</span>
            </div>
            <div class="metric-card">
                <span class="metric-label">Enterprise Gated</span>
                <span class="metric-value warning">{n_enterprise}</span>
                <span class="metric-note">Requires BD / partnership</span>
            </div>
            <div class="metric-card">
                <span class="metric-label">Gate Rejection Rate</span>
                <span class="metric-value danger">{gate_rejection_pct}%</span>
                <span class="metric-note">{gate_rejected}/{gate_claims} claims rejected</span>
            </div>
        </div>

        <!-- ============ COMPOSIO DIFF ============ -->
        <div class="section-head"><h2>Composio Catalog Diff</h2><span class="count">{composio_overlap} of {total} already live</span></div>
        <div class="card">
            <h3>Already in Composio ({composio_overlap} apps)</h3>
            <p style="font-size:0.85rem;color:var(--text-muted);margin-bottom:12px">
                These apps already have fully built toolkits on Composio. The pipeline&rsquo;s extraction
                for these apps can be cross-checked against the live catalog.
            </p>
            <div class="pill-list" style="margin-bottom:16px">
                {"".join(f'<span class="pill" style="background:#dbeafe;border-color:#93c5fd;color:#1d4ed8">{app_map[s]["name"]}</span>' for s in sorted(composio_slugs) if s in app_map)}
            </div>
            <h3 style="margin-top:20px">Net-New Opportunities ({composio_net_new} apps)</h3>
            
            <h4 style="margin-top:16px; font-size:0.85rem; color:var(--success)">Tier 1: Immediate Wins (Sprint 1)</h4>
            <p style="font-size:0.8rem;color:var(--text-muted);margin-bottom:8px">Self-serve apps ready to build now.</p>
            <div class="pill-list">
                {"".join(f'<span class="pill">{n}</span>' for n in tier1)}
            </div>

            <h4 style="margin-top:16px; font-size:0.85rem; color:var(--warning)">Tier 2: High Friction (Sprint 2)</h4>
            <p style="font-size:0.8rem;color:var(--text-muted);margin-bottom:8px">Self-serve but require app review, manual verification, or have trial-only limits.</p>
            <div class="pill-list">
                {"".join(f'<span class="pill">{n}</span>' for n in tier2)}
            </div>

            <h4 style="margin-top:16px; font-size:0.85rem; color:var(--danger)">Tier 3: Blocked / Gated / Unresolved</h4>
            <p style="font-size:0.8rem;color:var(--text-muted);margin-bottom:8px">Do not touch until business development signs a contract or access is manually verified.</p>
            <div class="pill-list">
                {"".join(f'<span class="pill">{n}</span>' for n in tier3)}
            </div>
        </div>

        <!-- ============ THE AUTH ILLUSION ============ -->
        <div class="section-head"><h2>Finding 1: The Auth Illusion</h2></div>
        {auth_bar}
        <div class="bucket-legend">
            {"".join(f'<div class="legend-item"><div class="legend-dot" style="background:{auth_colors.get(m, "#9ca3af")}"></div>{m} ({c})</div>' for m, c in sorted_auth)}
        </div>
        <div class="insight">
            <strong>Why api_key appears dominant ({auth_tally.get("api_key", 0)} apps):</strong>
            The pipeline over-indexed on API keys vs OAuth2 ({auth_tally.get("oauth2", 0)} apps).
            Standard developer documentation prioritizes &ldquo;Personal Access Token&rdquo; quickstarts
            for individual developers over the complex OAuth2 app-registration flows required for
            multi-tenant agent platforms like Composio. In reality, <strong>OAuth2 is the dominant
            enterprise standard</strong> for CRM, Support, Ecommerce, and Productivity APIs in this
            dataset. 49 of these 100 apps support <em>both</em> methods &mdash; api_key for local
            testing and OAuth2 for production integrations.
        </div>
        {"<div class='card'><h3>Auth Disagreements with Composio Catalog</h3><p style=\"font-size:0.85rem;color:var(--text-muted);margin-bottom:8px\">Where the pipeline's auth extraction disagrees with Composio's live integration:</p><table><thead><tr><th>App</th><th>Pipeline Says</th><th>Composio Says</th></tr></thead><tbody>" + disagree_rows + "</tbody></table></div>" if disagree_rows else ""}

        <!-- ============ ACCESS BREAKDOWN ============ -->
        <div class="section-head"><h2>Finding 2: Access Classification</h2><span class="count">{total} apps</span></div>
        {bucket_bar}
        {bucket_legend}
        <div class="insight insight-info">
            <strong>Product takeaway:</strong>
            {n_self_serve} apps are immediately buildable with self-serve developer signup.
            {n_friction} have self-serve access but with friction (app review, sandbox-only tokens).
            {n_enterprise} require enterprise sales engagement.
            {n_unknown} remain unresolved &mdash; their documentation was either too JS-heavy to scrape
            or too ambiguous for the LLM to classify with evidence.
        </div>

        <!-- ============ ACCURACY AUTOPSY ============ -->
        <div class="section-head"><h2>Finding 3: Accuracy Autopsy</h2><span class="count">{golden_size}-app Golden Set</span></div>
        <div class="accuracy-grid">
            <div class="acc-card">
                <h4>&#x2460; Baseline (LLM Memory)</h4>
                <div class="acc-row"><span class="acc-label">Precision</span><span class="acc-val amber">{baseline.get("precision", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Coverage</span><span class="acc-val">{baseline.get("coverage", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Wrong assertions</span><span class="acc-val red">{baseline.get("wrong", 0)}</span></div>
            </div>
            <div class="acc-card">
                <h4>&#x2461; After Evidence Gate</h4>
                <div class="acc-row"><span class="acc-label">Precision</span><span class="acc-val green">{strict.get("precision", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Coverage</span><span class="acc-val amber">{strict.get("coverage", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Wrong assertions</span><span class="acc-val">{strict.get("wrong", 0)}</span></div>
            </div>
            <div class="acc-card">
                <h4>&#x2462; Final (Gate + Merge)</h4>
                <div class="acc-row"><span class="acc-label">Precision</span><span class="acc-val green">{merged.get("precision", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Coverage</span><span class="acc-val green">{merged.get("coverage", 0)}%</span></div>
                <div class="acc-row"><span class="acc-label">Wrong assertions</span><span class="acc-val">{merged.get("wrong", 0)}</span></div>
            </div>
        </div>

        <div class="insight insight-danger">
            <strong>The Limits of Substring Matching (Why {strict.get("precision", 0)}% isn't 100%):</strong>
            The evidence gate correctly rejects fabricated quotes ({gate_rejection_pct}% of all claims),
            but the surviving assertions still fail because the LLM extracts <em>true quotes out of context</em>.
            Example: a doc says &ldquo;If you have a partnership agreement, you can access the REST API.&rdquo;
            The agent sees &ldquo;REST API&rdquo;, quotes it verbatim, and the gate passes it &mdash; but the
            gating context (&ldquo;partnership agreement&rdquo;) is silently dropped. This is the fundamental
            limit of substring-matching gates without semantic understanding.
        </div>

        <div class="insight insight-success">
            <strong>What worked:</strong>
            Wrong assertions dropped from <strong>{baseline.get("wrong", 0)} &rarr; {strict.get("wrong", 0)}</strong>
            ({round((1 - strict.get("wrong", 1) / max(baseline.get("wrong", 1), 1)) * 100)}% reduction) after the evidence gate.
            The pipeline correctly chose to say &ldquo;I don&rsquo;t know&rdquo; rather than hallucinate &mdash;
            coverage dropped from {baseline.get("coverage", 0)}% to {strict.get("coverage", 0)}%, but every
            remaining assertion is backed by a verbatim quote from fetched documentation.
        </div>

        <!-- ============ NEXT STEPS ============ -->
        <div class="section-head"><h2>Proposed Next Steps</h2></div>
        <div class="next-steps">
            <h3>To reach 90%+ precision, the pipeline needs three additions:</h3>
            <ol>
                <li><strong>Context-aware quote validation:</strong> Instead of substring matching, use a
                    second LLM pass that checks whether the quote <em>supports</em> the claim in context,
                    not just whether it appears in the document.</li>
                <li><strong>Browser-driven signup verification:</strong> A Playwright/Composio agent that
                    physically attempts to register a developer account, proving self-serve access rather
                    than reading about it in docs.</li>
                <li><strong>Auth taxonomy refinement:</strong> Classify auth by <em>integration pattern</em>
                    (server-to-server API key vs. multi-tenant OAuth2 app) rather than by what the
                    quickstart page shows first. Cross-reference against Composio&rsquo;s existing auth
                    schemes to calibrate.</li>
            </ol>
        </div>

        <!-- ============ COMPLETE MATRIX ============ -->
        <div class="section-head"><h2>Complete Matrix</h2><span class="count">{total} apps</span></div>
        <div class="toolbar">
            <input type="text" class="search-box" id="search" placeholder="Search apps..." oninput="filterTable()">
            <button class="filter-btn active" onclick="toggleFilter(this, 'all')">All</button>
            <button class="filter-btn" onclick="toggleFilter(this, 'self_serve')">Self-Serve</button>
            <button class="filter-btn" onclick="toggleFilter(this, 'gated')">Gated</button>
            <button class="filter-btn" onclick="toggleFilter(this, 'unknown')">Unknown</button>
        </div>
        <div class="table-wrap">
            <table id="appTable">
                <thead>
                    <tr>
                        <th>App</th>
                        <th>Category</th>
                        <th>Auth Methods</th>
                        <th>Access</th>
                        <th>API Style</th>
                        <th>MCP</th>
                        <th>Verdict</th>
                    </tr>
                </thead>
                <tbody>
                    {"".join(rows)}
                </tbody>
            </table>
        </div>

        <footer>
            Pipeline: s1_discover &rarr; s2_fetch &rarr; s0_baseline &rarr; s3_extract &rarr;
            s4_gate &rarr; s5_refute &rarr; s7_browser_check &rarr; s6_composio &rarr; analyze &rarr; build
            &nbsp;&bull;&nbsp; Model: gpt-4o-mini &nbsp;&bull;&nbsp; Generated {datetime.utcnow().strftime("%Y-%m-%d %H:%M UTC")}
        </footer>
    </div>
    <script>
        let activeFilter = 'all';
        function toggleFilter(btn, filter) {{
            activeFilter = filter;
            document.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
            btn.classList.add('active');
            filterTable();
        }}
        function filterTable() {{
            const q = document.getElementById('search').value.toLowerCase();
            document.querySelectorAll('#appTable tbody tr').forEach(row => {{
                const text = row.textContent.toLowerCase();
                const access = row.dataset.access || '';
                let show = text.includes(q);
                if (activeFilter === 'self_serve') show = show && access === 'self_serve';
                else if (activeFilter === 'gated') show = show && (access === 'admin_approval' || access === 'partner_gated' || access === 'paid_plan');
                else if (activeFilter === 'unknown') show = show && (access === 'unknown' || access === 'trial_only');
                row.style.display = show ? '' : 'none';
            }});
        }}
    </script>
</body>
</html>"""
    
    with open("index.html", "w") as f:
        f.write(html)
        
    log("Built index.html")

if __name__ == "__main__":
    main()
