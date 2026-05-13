from __future__ import annotations

import smtplib
import uuid
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Any, Dict, List, Optional

import pandas as pd

from src.config import Config
from src.db.repository import DQRepository
from src.core.dimension_translations import DIMENSION_TRANSLATION
from src.utils.logger import logger


def _dim_fr(dim: str) -> str:
    """Translate a dimension to its French label (Consistency → Cohérence,
    Completeness → Complétude, etc.).  Falls back to the original value if
    the dimension is unknown."""
    return DIMENSION_TRANSLATION.get(str(dim or ""), str(dim or ""))


class AlertingService:
    def __init__(self, repo: DQRepository) -> None:
        self._repo = repo

    # ── Per-scan alerts ────────────────────────────────────────────────────

    def process_scan_results(
        self,
        results: List[Dict[str, Any]],
        tables_meta: Optional[pd.DataFrame] = None,
    ) -> Dict[str, int]:
        """Send one email per (recipient × domain) for all FAIL/WARN results.

        Each Data Owner and Data Steward receives ONE email per domain they
        are responsible for, scoped to that domain only.  An owner with 3
        domains thus receives 3 separate emails on the same scan.

        Returns {sent, skipped, errors}.
        """
        if not Config.alert_enabled():
            logger.info("AlertingService: SMTP not configured — alerts skipped.")
            return {"sent": 0, "skipped": len(results), "errors": 0}

        return self._dispatch_domain_emails(
            results=results,
            tables_meta=tables_meta,
            trigger_event="scan_complete",
            log_prefix="Scan alert",
        )

    # ── Weekly domain report (one email per Data Owner / Steward) ──────────

    def send_weekly_domain_report(
        self, tables_meta: Optional[pd.DataFrame] = None,
    ) -> Dict[str, int]:
        """Send the weekly domain email — IDENTICAL in template, subject and
        recipient grouping to the per-scan email.

        Source data: `repo.get_latest_results()`, which already returns the
        most recent run per (zone, table, column, dimension, rule).  This
        means that even if multiple scans ran during the week, only the
        LAST scan's results are used — exactly as required.

        Returns {sent, skipped, errors}.
        """
        if not Config.alert_enabled():
            logger.info("Weekly report skipped - SMTP not configured.")
            return {"sent": 0, "skipped": 0, "errors": 0}

        latest = self._repo.get_latest_results()
        if latest is None or latest.empty:
            logger.info("Weekly report skipped - no scan results in dq_runs.")
            return {"sent": 0, "skipped": 0, "errors": 0}

        # Convert the latest-results DataFrame into the same list-of-dicts
        # shape that an in-memory scan produces.  The columns of dq_runs
        # already align with what process_scan_results expects (table_name,
        # column_name, dimension, rule_name, rule_type, severity, pass_ratio,
        # failed_count, status, owner_email, steward_email, data_object,
        # run_id), so a direct to_dict('records') is sufficient.
        results: List[Dict[str, Any]] = latest.to_dict("records")

        return self._dispatch_domain_emails(
            results=results,
            tables_meta=tables_meta,
            trigger_event="weekly_report",
            log_prefix="Weekly report",
        )

    # ── Shared dispatcher: builds the SAME email for scan and weekly ───────

    def _dispatch_domain_emails(
        self,
        results: List[Dict[str, Any]],
        tables_meta: Optional[pd.DataFrame],
        trigger_event: str,
        log_prefix: str,
    ) -> Dict[str, int]:
        """Group results by domain, then send ONE email per
        (recipient × domain) using `_build_scan_alert_html`.

        This is the single source of truth used by both the per-scan path
        (`process_scan_results`) and the weekly path
        (`send_weekly_domain_report`), so the email body, subject template
        and recipient grouping are guaranteed to be identical between the
        two flows.

        Args:
            results       : full list of rule results (PASS + WARN + FAIL).
            tables_meta   : tables sheet (table_name → domain / owner / steward).
            trigger_event : tag stored in dq_alert_log
                            ("scan_complete" or "weekly_report").
            log_prefix    : human-readable prefix used in info logs.

        Returns: {sent, skipped, errors}.
        """
        if not results:
            return {"sent": 0, "skipped": 0, "errors": 0}

        # Build lookup: table_name -> {domain, owner_email, steward_email,
        # data_owner, data_steward}.  Anything missing falls back to "" so
        # downstream code can filter cleanly.
        meta_by_table: Dict[str, Dict[str, str]] = {}
        if tables_meta is not None and not tables_meta.empty:
            cols = ("table_name", "domain", "owner_email", "steward_email",
                    "data_owner", "data_steward")
            tm = tables_meta.copy()
            for c in cols:
                if c not in tm.columns:
                    tm[c] = ""
                tm[c] = tm[c].fillna("").astype(str).str.strip()
            for _, row in tm.iterrows():
                meta_by_table[row["table_name"]] = {
                    "domain":         row["domain"],
                    "owner_email":    row["owner_email"],
                    "steward_email":  row["steward_email"],
                    "data_owner":     row.get("data_owner", ""),
                    "data_steward":   row.get("data_steward", ""),
                }

        # Group items by domain.  Each bucket carries TWO lists:
        #   - all_items:  every rule run on the domain (PASS + WARN + FAIL),
        #                 used to compute scores that match the dashboard
        #                 (which averages pass_ratio across all rules, not
        #                 just failures).
        #   - bad_items:  WARN/FAIL only.  Used as the source for the
        #                 "Anomalies majeures" table.  Empty bad_items is
        #                 NOT a reason to skip the email — recipients still
        #                 need their weekly / per-scan score summary, and
        #                 the anomalies table simply renders
        #                 "Aucune anomalie a signaler".
        #
        # Recipients are resolved from tables_meta for EVERY domain that
        # has at least one rule run (PASS / WARN / FAIL alike), not only
        # from FAIL/WARN rows — otherwise an all-green domain would have
        # no one to email.
        buckets: Dict[str, Dict[str, Any]] = {}

        for r in results:
            tname = r.get("table_name", "")
            m = meta_by_table.get(tname, {})
            domain = m.get("domain", "")
            if not domain or domain.lower() == "nan":
                continue
            b = buckets.setdefault(
                domain, {"all_items": [], "bad_items": [], "recipients": {}})
            b["all_items"].append(r)
            if r.get("status") in ("FAIL", "WARN"):
                b["bad_items"].append(r)
            # Owners/stewards may be specified at the engine level (in r) or
            # only in tables_meta — accept both, prefer engine-supplied.
            oe = (r.get("owner_email") or m.get("owner_email") or "").strip()
            se = (r.get("steward_email") or m.get("steward_email") or "").strip()
            if "@" in oe:
                b["recipients"].setdefault(
                    oe, {"role": "Data Owner", "name": m.get("data_owner", "")})
            if "@" in se:
                b["recipients"].setdefault(
                    se, {"role": "Data Steward", "name": m.get("data_steward", "")})

        sent = errors = 0
        alert_log: List[Dict[str, Any]] = []
        for domain, bucket in buckets.items():
            all_items  = bucket["all_items"]
            bad_items  = bucket["bad_items"]
            recipients = bucket["recipients"]
            if not recipients:
                logger.info(
                    f"AlertingService: domain '{domain}' has "
                    f"{len(all_items)} rule(s) but no recipients — skipped."
                )
                continue
            n_bad = len(bad_items)
            for email, info in recipients.items():
                try:
                    if n_bad > 0:
                        subject = (
                            f"[OCP DQ] {domain} - {n_bad} anomalie(s) detectee(s) - "
                            f"{datetime.now().strftime('%Y-%m-%d')}"
                        )
                    else:
                        # All-green: keep the domain + date in the subject so
                        # the recipient can still file / search the email.
                        subject = (
                            f"[OCP DQ] {domain} - Aucune anomalie - "
                            f"{datetime.now().strftime('%Y-%m-%d')}"
                        )
                    html = self._build_scan_alert_html(
                        all_items=all_items,
                        bad_items=bad_items,
                        tables_meta=tables_meta,
                        recipient_email=email,
                        recipient_name=info["name"],
                        recipient_role=info["role"],
                        domain_name=domain,
                    )
                    self._send_raw(email, subject, html)
                    sent += 1
                    logger.info(
                        f"{log_prefix} -> {email} ({info['role']}, "
                        f"domain={domain}, {n_bad} anomaly/ies, "
                        f"{len(all_items)} rule(s) scored)"
                    )
                    # Log one entry per delivery.  When there are no
                    # anomalies, log a single synthetic entry so the
                    # alert log still records that the email went out.
                    log_items = bad_items if bad_items else [{
                        "run_id":       all_items[0].get("run_id", "") if all_items else "",
                        "table_name":   "",
                        "column_name":  "",
                        "dimension":    "",
                        "rule_type":    "",
                        "severity":     "",
                        "pass_ratio":   1.0,
                        "failed_count": 0,
                        "status":       "PASS",
                    }]
                    for item in log_items:
                        alert_log.append(self._make_log_entry(
                            item, email, delivered=1,
                            trigger_event=trigger_event))
                except Exception as e:
                    errors += 1
                    logger.error(
                        f"AlertingService: failed to send to {email} "
                        f"(domain={domain}): {e}"
                    )
                    log_items = bad_items if bad_items else [{
                        "run_id":       all_items[0].get("run_id", "") if all_items else "",
                        "table_name":   "",
                        "column_name":  "",
                        "dimension":    "",
                        "rule_type":    "",
                        "severity":     "",
                        "pass_ratio":   1.0,
                        "failed_count": 0,
                        "status":       "PASS",
                    }]
                    for item in log_items:
                        alert_log.append(self._make_log_entry(
                            item, email, delivered=0, error=str(e),
                            trigger_event=trigger_event))

        if alert_log:
            self._repo.log_alerts_bulk(alert_log)
        return {"sent": sent, "skipped": 0, "errors": errors}

    # ── Correction workflow notifications ──────────────────────────────────

    def notify_owner_for_approval(
        self, issue: Dict[str, Any], steward_name: str = "",
    ) -> bool:
        owner_email = issue.get("owner_email", "")
        if not owner_email or not Config.alert_enabled():
            return False
        try:
            subject = (f"[OCP DQ] Correction a approuver - "
                       f"{issue.get('table_name')}.{issue.get('column_name')}")
            self._send_raw(owner_email, subject,
                           self._build_approval_request_html(issue, steward_name))
            return True
        except Exception as e:
            logger.error(f"notify_owner_for_approval: {e}")
            return False

    def notify_steward_approved(self, issue: Dict[str, Any]) -> bool:
        steward_email = issue.get("steward_email", "")
        if not steward_email or not Config.alert_enabled():
            return False
        try:
            subject = (f"[OCP DQ] Correction approuvee - "
                       f"{issue.get('table_name')}.{issue.get('column_name')}")
            self._send_raw(steward_email, subject, self._build_approved_html(issue))
            return True
        except Exception as e:
            logger.error(f"notify_steward_approved: {e}")
            return False

    def notify_steward_rejected(self, issue: Dict[str, Any]) -> bool:
        steward_email = issue.get("steward_email", "")
        if not steward_email or not Config.alert_enabled():
            return False
        try:
            subject = (f"[OCP DQ] Correction rejetee - "
                       f"{issue.get('table_name')}.{issue.get('column_name')}")
            self._send_raw(steward_email, subject, self._build_rejected_html(issue))
            return True
        except Exception as e:
            logger.error(f"notify_steward_rejected: {e}")
            return False

    # ── SMTP ───────────────────────────────────────────────────────────────

    def _send_raw(self, to: str, subject: str, html_body: str) -> None:
        user = Config.SMTP_USER
        pwd  = Config.SMTP_PASSWORD
        if not user or not pwd:
            logger.warning(f"[ALERT-SKIPPED] SMTP not configured. To:{to} | {subject}")
            return
        msg = MIMEMultipart("alternative")
        msg["Subject"] = subject
        msg["From"]    = f"{Config.SMTP_FROM} <{user}>"
        msg["To"]      = to
        msg.attach(MIMEText(html_body, "html", "utf-8"))
        with smtplib.SMTP(Config.SMTP_HOST, Config.SMTP_PORT,
                          timeout=Config.SMTP_TIMEOUT) as srv:
            srv.ehlo()
            srv.starttls()
            srv.login(user, pwd)
            srv.sendmail(user, [to], msg.as_string())
        logger.info(f"Email sent -> {to} | {subject}")

    # ── HTML builders ──────────────────────────────────────────────────────

    def _build_scan_alert_html(
        self,
        all_items: Optional[List[Dict[str, Any]]] = None,
        bad_items: Optional[List[Dict[str, Any]]] = None,
        tables_meta: Optional[pd.DataFrame] = None,
        recipient_email: str = "",
        recipient_name: str = "",
        recipient_role: str = "",
        domain_name: str = "",
        # Backward-compat: callers that still pass a single positional
        # `items` list (treated as everything = bad_items, no separate
        # scoring set) keep working.
        items: Optional[List[Dict[str, Any]]] = None,
    ) -> str:
        """Build the per-scan email body, scoped to ONE domain and ONE recipient.

        - `all_items` : every rule run on the domain (PASS + WARN + FAIL).
                        Used for the global / sub-domain / data-object scores
                        so they MATCH the dashboard, which averages
                        `pass_ratio` across all rules — not just failures.
        - `bad_items` : WARN/FAIL only.  Used for the "Anomalies majeures"
                        table.

        Layout:
          - Global score (one tile)
          - Sub-domain → data object scores
          - Top anomalies (table / colonne / dimension / score), worst-first
        """
        # Backward-compat path
        if all_items is None and items is not None:
            all_items = items
        if bad_items is None:
            bad_items = [r for r in (all_items or []) if r.get("status") in ("FAIL", "WARN")]
        all_items = all_items or []

        def _prep(rows: List[Dict[str, Any]]) -> pd.DataFrame:
            """Normalise types and merge sub_domain / domain from meta.

            Both DataFrames (full + bad) need identical normalisation, so
            this is factored out to keep the two scoring contexts strictly
            consistent.
            """
            df = pd.DataFrame(rows)
            for c in ("table_name", "column_name", "dimension", "rule_name",
                      "rule_type", "severity", "status", "pass_ratio",
                      "failed_count", "data_object"):
                if c not in df.columns:
                    df[c] = "" if c not in ("pass_ratio", "failed_count") else 0
            df["pass_ratio"] = pd.to_numeric(df["pass_ratio"], errors="coerce").fillna(0.0)
            df["failed_count"] = pd.to_numeric(df["failed_count"], errors="coerce").fillna(0).astype(int)
            if tables_meta is not None and not tables_meta.empty:
                meta = tables_meta.copy()
                cols_keep = [c for c in ("table_name", "domain", "sub_domain", "data_object")
                             if c in meta.columns]
                if "table_name" in cols_keep:
                    meta = meta[cols_keep].drop_duplicates(subset=["table_name"])
                    if "data_object" in meta.columns and "data_object" in df.columns:
                        meta = meta.drop(columns=["data_object"])
                    df = df.merge(meta, on="table_name", how="left")
            for c in ("domain", "sub_domain", "data_object"):
                if c not in df.columns:
                    df[c] = ""
                df[c] = df[c].fillna("").astype(str).str.strip()
                df[c] = df[c].replace({"": "(non classe)", "nan": "(non classe)"})
            return df

        df_all = _prep(all_items)   # used for ALL score computations
        df_bad = _prep(bad_items)   # used for anomalies table only

        # ── Global / sub-domain / data-object scores (from ALL rules,
        # so they match the dashboard which averages pass_ratio across
        # every rule run on the domain — not just failures) ────────────────
        total_anomalies = len(df_bad)
        total_rules     = len(df_all)
        score      = round(float(df_all["pass_ratio"].mean()) * 100, 1) if total_rules else 0.0
        score_color  = "#009639" if score >= 90 else "#F59E0B" if score >= 75 else "#EF4444"
        health_label = "Bonne" if score >= 90 else "A surveiller" if score >= 75 else "Critique"

        # ── Sub-domain → data object hierarchy (domain is fixed for the email) ─
        hierarchy_rows = ""
        for sub, sub_df in df_all.groupby("sub_domain"):
            sub_score = round(float(sub_df["pass_ratio"].mean()) * 100, 1)
            sub_color = "#009639" if sub_score >= 90 else "#F59E0B" if sub_score >= 75 else "#EF4444"
            hierarchy_rows += (
                f"<tr><td colspan='2' style='padding:10px 12px;background:#f1f5f9;"
                f"font-weight:700;color:#1f2937;font-size:13px;"
                f"border-top:1px solid #e5e7eb'>"
                f"{sub}"
                f"<span style='float:right;color:{sub_color};font-weight:700'>"
                f"{sub_score}%</span>"
                f"</td></tr>"
            )
            for obj, obj_df in sub_df.groupby("data_object"):
                obj_score = round(float(obj_df["pass_ratio"].mean()) * 100, 1)
                obj_color = "#009639" if obj_score >= 90 else "#F59E0B" if obj_score >= 75 else "#EF4444"
                n_tbls    = int(obj_df["table_name"].nunique())
                hierarchy_rows += (
                    f"<tr>"
                    f"<td style='padding:7px 12px 7px 28px;border-bottom:1px solid #f0f0f0;"
                    f"font-size:12.5px'>{obj}"
                    f"<span style='color:#94a3b8;font-size:11px;margin-left:6px'>"
                    f"({n_tbls} table(s))</span></td>"
                    f"<td style='padding:7px 12px;border-bottom:1px solid #f0f0f0;"
                    f"color:{obj_color};font-weight:700;text-align:right;font-size:12.5px'>"
                    f"{obj_score}%</td>"
                    f"</tr>"
                )

        # ── Anomalies majeures: WORST scores across the domain ─────────────
        # Sorted purely by pass_ratio ascending (lowest score first), no
        # severity tiebreaker — "anomalies majeures" = the rules dragging
        # the domain score down the most.  Source: bad_items (WARN/FAIL).
        df_sorted = df_bad.sort_values("pass_ratio", ascending=True).head(15)

        # Build deep-link URL for each anomaly row.  Clicking the row in the
        # email opens the platform on "Vue Lignes en Échec" with the table,
        # the attribute (column) AND the dimension already pre-selected,
        # so the user lands directly on the failing rows for that anomaly.
        # The query-param handler lives in app.py (`_stash_deep_link_from_url`
        # + `_route_deep_link`).
        from urllib.parse import quote_plus as _q
        from html import escape as _hesc

        def _deep_link(tbl: str, col: str, dim: str, dom: str) -> str:
            base = (Config.PLATFORM_URL or "").rstrip("/")
            # Build the raw URL, then HTML-escape it so the `&` between
            # query parameters becomes `&amp;` inside the href attribute.
            # Some email clients (notably strict Outlook builds) otherwise
            # truncate the URL at the first unescaped `&`, which is what
            # was breaking column / dimension pre-selection on Maintenance
            # & Fiabilité — the domain itself contains "&", and the URL
            # carries four more.  Procurement was unaffected because its
            # column names are ASCII and short enough that a truncated
            # URL still happened to look "right".
            url = (
                f"{base}/?nav=lignes"
                f"&domain={_q(dom or '')}"
                f"&table={_q(tbl or '')}"
                f"&column={_q(col or '')}"
                f"&dimension={_q(dim or '')}"
            )
            return _hesc(url, quote=True)

        anomaly_rows = ""
        for _, r in df_sorted.iterrows():
            rule_score = round(float(r.get("pass_ratio", 0)) * 100, 1)
            score_col  = "#EF4444" if rule_score < 75 else "#F59E0B" if rule_score < 90 else "#009639"
            _tbl  = str(r.get("table_name", "") or "")
            _col_ = str(r.get("column_name", "") or "")
            _dim  = str(r.get("dimension", "") or "")
            _dobj = str(r.get("data_object", "") or "—")
            _link = _deep_link(_tbl, _col_, _dim, domain_name)
            # Each <td> wraps its content in an <a> so the entire row acts
            # as a clickable link in email clients that support it (Outlook,
            # Gmail, Apple Mail).  The link colour is forced to inherit so
            # the cell content keeps its original styling (no blue underline).
            _A = (
                f"<a href='{_link}' "
                f"style='color:inherit;text-decoration:none;display:block'>"
            )
            _AC = "</a>"
            anomaly_rows += (
                f"<tr style='cursor:pointer'>"
                f"<td style='padding:8px 10px;border-bottom:1px solid #f0f0f0;"
                f"font-weight:600;font-size:12.5px'>{_A}{_tbl}{_AC}</td>"
                f"<td style='padding:8px 10px;border-bottom:1px solid #f0f0f0;font-size:12.5px;"
                f"color:#475569'>{_A}{_dobj}{_AC}</td>"
                f"<td style='padding:8px 10px;border-bottom:1px solid #f0f0f0;font-size:12.5px'>"
                f"{_A}{_col_}{_AC}</td>"
                f"<td style='padding:8px 10px;border-bottom:1px solid #f0f0f0;font-size:12.5px'>"
                f"{_A}{_dim_fr(_dim)}{_AC}</td>"
                f"<td style='padding:8px 10px;border-bottom:1px solid #f0f0f0;"
                f"color:{score_col};font-weight:700;text-align:right;font-size:12.5px'>"
                f"{_A}{rule_score}%{_AC}</td>"
                f"</tr>"
            )
        if not anomaly_rows:
            anomaly_rows = (
                "<tr><td colspan='5' style='padding:14px;text-align:center;"
                "color:#009639;font-weight:600;font-size:12.5px'>"
                "Aucune anomalie a signaler.</td></tr>"
            )

        if recipient_name:
            greeting = f"Bonjour <strong>{recipient_name}</strong>,"
        elif recipient_role:
            greeting = f"Bonjour <strong>{recipient_role}</strong>,"
        else:
            greeting = "Bonjour,"
        domain_label = domain_name or "votre perimetre"
        role_phrase = (
            f" En tant que <strong>{recipient_role}</strong> du domaine "
            f"<strong>{domain_label}</strong>, vous etes destinataire de ce rapport."
            if recipient_role else ""
        )

        # Intro paragraph adapts to whether anomalies were found.  Both
        # cases share the same closing sentence so the layout below
        # (scores + sub-domain breakdown + anomalies table) stays
        # identical between the two cases.
        if total_anomalies > 0:
            intro_paragraph = (
                f"Le scan qualite vient de detecter <strong>{total_anomalies}</strong> "
                f"anomalie(s) sur le domaine <strong>{domain_label}</strong>."
                f"{role_phrase} Vous trouverez ci-dessous le score global, "
                f"le detail par sous-domaine et objet de donnees, ainsi que "
                f"les principales anomalies a traiter."
            )
        else:
            intro_paragraph = (
                f"Aucune anomalie n'a ete detectee sur le domaine "
                f"<strong>{domain_label}</strong> lors du dernier scan."
                f"{role_phrase} Vous trouverez ci-dessous le score global "
                f"et le detail par sous-domaine et objet de donnees."
            )

        return f"""<html><body style='font-family:Arial,sans-serif;color:#1f2937;margin:0;padding:0;background:#f5f5f5'>
<div style='max-width:760px;margin:auto;background:#fff'>

  <div style='background:#009639;padding:20px 28px'>
    <h2 style='color:#fff;margin:0;font-size:1.25rem;letter-spacing:.3px'>
      Rapport Data Quality
    </h2>
    <p style='color:#d1fae5;margin:6px 0 0;font-size:.85rem'>
    Domaine {domain_label} &middot;
      {datetime.now().strftime('%d/%m/%Y %H:%M')}
    </p>
  </div>

  <div style='padding:26px 28px;border:1px solid #e5e7eb;border-top:none'>

    <p style='margin-top:0;font-size:15px'>{greeting}</p>
    <p style='font-size:14px;line-height:1.55'>
      {intro_paragraph}
    </p>

    <div style='background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;
                padding:22px;margin:18px 0 22px;text-align:center'>
      <div style='font-size:2.6rem;font-weight:800;color:{score_color};line-height:1'>
        {score}%
      </div>
      <div style='font-size:.78rem;color:#6b7280;margin-top:6px;
                  text-transform:uppercase;letter-spacing:.06em'>
        Score global du domaine
      </div>
      <div style='font-size:.85rem;color:{score_color};margin-top:8px;
                  font-weight:700'>{health_label}</div>
    </div>

    <h3 style='font-size:.95rem;margin:22px 0 8px;color:#1f2937;
               border-left:3px solid #0054A6;padding-left:10px'>
      Score par sous-domaine et objet de donnees
    </h3>
    <table style='width:100%;border-collapse:collapse;font-size:13px;
                  border:1px solid #e5e7eb;border-radius:6px;overflow:hidden'>
      <tbody>{hierarchy_rows}</tbody>
    </table>

    <h3 style='font-size:.95rem;margin:24px 0 8px;color:#1f2937;
               border-left:3px solid #EF4444;padding-left:10px'>
      Anomalies majeures
    </h3>
    <p style='font-size:12.5px;color:#6b7280;margin:0 0 10px'>
      Top 15 des regles en echec triees par score croissant
      (les plus impactantes en premier).
      Cliquez sur une ligne pour ouvrir directement le detail des lignes en echec.
    </p>
    <table style='width:100%;border-collapse:collapse;font-size:12.5px'>
      <thead>
        <tr style='background:#f1f5f9'>
          <th style='padding:9px 10px;text-align:left;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Table</th>
          <th style='padding:9px 10px;text-align:left;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Objet de donnees</th>
          <th style='padding:9px 10px;text-align:left;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Colonne</th>
          <th style='padding:9px 10px;text-align:left;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Dimension</th>
          <th style='padding:9px 10px;text-align:right;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Score</th>
        </tr>
      </thead>
      <tbody>{anomaly_rows}</tbody>
    </table>

    <p style='background:#eff6ff;border-left:4px solid #0054A6;padding:12px 16px;
              margin:24px 0 0;font-size:13px;color:#1f2937'>
      Connectez-vous a la plateforme pour consulter le detail des lignes en
      erreur et declencher des corrections.
    </p>

    <p style='margin-top:18px'>
      <a href='{Config.PLATFORM_URL}' style='background:#009639;color:#fff;
         padding:11px 22px;border-radius:6px;text-decoration:none;font-weight:600;
         display:inline-block;font-size:13.5px'>
         Ouvrir la plateforme DQ
      </a>
    </p>

  </div>



</div></body></html>"""

    def _build_approval_request_html(
        self, issue: Dict[str, Any], steward_name: str,
    ) -> str:
        return f"""
        <html><body style='font-family:Arial,sans-serif;color:#1f2937'>
        <div style='max-width:680px;margin:auto;padding:24px'>
          <h2 style='color:#009639'>Demande d'approbation de correction</h2>
          <p>Le Data Steward <strong>{steward_name or 'inconnu'}</strong>
          a soumis une correction pour votre validation :</p>
          <table style='width:100%;border-collapse:collapse;font-size:13px;
          background:#f9fafb;border-radius:6px'>
            <tr><td style='padding:8px 12px;font-weight:600'>Table</td>
                <td style='padding:8px 12px'>{issue.get('table_name','')}</td></tr>
            <tr><td style='padding:8px 12px;font-weight:600'>Colonne</td>
                <td style='padding:8px 12px'>{issue.get('column_name','')}</td></tr>
            <tr><td style='padding:8px 12px;font-weight:600'>Lignes KO</td>
                <td style='padding:8px 12px'>{issue.get('failed_count',0)}</td></tr>
            <tr><td style='padding:8px 12px;font-weight:600'>Solution proposee</td>
                <td style='padding:8px 12px'>{issue.get('proposed_solution','')}</td></tr>
          </table>
          <p style='margin-top:20px'>
            <a href='{Config.PLATFORM_URL}' style='background:#009639;color:#fff;
            padding:10px 20px;border-radius:6px;text-decoration:none'>
            Reviser et approuver</a>
          </p>
        </div></body></html>
        """

    def _build_approved_html(self, issue: Dict[str, Any]) -> str:
        return f"""
        <html><body style='font-family:Arial,sans-serif;color:#1f2937'>
        <div style='max-width:680px;margin:auto;padding:24px'>
          <h2 style='color:#009639'>Correction approuvee</h2>
          <p>Votre correction pour
          <strong>{issue.get('table_name','')}.{issue.get('column_name','')}</strong>
          a ete approuvee par <strong>{issue.get('approved_by','le Data Owner')}</strong>.</p>
          <p>Vous pouvez telecharger le CSV de patch depuis la plateforme et le
          transmettre au Custodian.</p>
          <a href='{Config.PLATFORM_URL}' style='background:#009639;color:#fff;
          padding:10px 20px;border-radius:6px;text-decoration:none'>
          Telecharger le CSV</a>
        </div></body></html>
        """

    def _build_rejected_html(self, issue: Dict[str, Any]) -> str:
        return f"""
        <html><body style='font-family:Arial,sans-serif;color:#1f2937'>
        <div style='max-width:680px;margin:auto;padding:24px'>
          <h2 style='color:#EF4444'>Correction rejetee</h2>
          <p>Votre correction pour
          <strong>{issue.get('table_name','')}.{issue.get('column_name','')}</strong>
          a ete rejetee.</p>
          <blockquote style='background:#fef2f2;border-left:4px solid #EF4444;
          padding:10px 16px;border-radius:0 6px 6px 0'>
            {issue.get('owner_comment', 'Aucun commentaire.')}
          </blockquote>
          <p>L'issue a ete renvoyee en statut <em>in_progress</em>.
          Veuillez revoir votre correction.</p>
          <a href='{Config.PLATFORM_URL}' style='background:#D97706;color:#fff;
          padding:10px 20px;border-radius:6px;text-decoration:none'>
          Modifier la correction</a>
        </div></body></html>
        """

    def _build_domain_report_html(
        self,
        results: pd.DataFrame,
        meta_rows: pd.DataFrame,
        domain_name: str,
        recipient_name: str,
        recipient_role: str = "Data Owner",
    ) -> str:
        merged = results.merge(
            meta_rows[["table_name", "sub_domain", "data_object"]].drop_duplicates(
                subset=["table_name"]),
            on="table_name", how="left")

        total   = len(merged)
        n_pass  = int((merged["status"] == "PASS").sum())
        n_warn  = int((merged["status"] == "WARN").sum())
        n_fail  = int((merged["status"] == "FAIL").sum())
        n_crit  = int((merged.get("severity", "") == "critical").sum()) if "severity" in merged.columns else 0
        score   = round(float(merged["pass_ratio"].mean()) * 100, 1) if "pass_ratio" in merged.columns else 0.0
        n_tables = int(merged["table_name"].nunique()) if "table_name" in merged.columns else 0
        score_color = "#009639" if score >= 90 else "#F59E0B" if score >= 75 else "#EF4444"
        health_label = "Bonne" if score >= 90 else "A surveiller" if score >= 75 else "Critique"

        # Sub-domain → data object breakdown
        sub_rows = ""
        for sub, sub_df in merged.groupby("sub_domain", dropna=False):
            sub_score = round(float(sub_df["pass_ratio"].mean()) * 100, 1)
            sub_color = "#009639" if sub_score >= 90 else "#F59E0B" if sub_score >= 75 else "#EF4444"
            sub_label = str(sub) if pd.notna(sub) and str(sub) != "nan" else "(non classe)"
            sub_rows += (
                f"<tr><td colspan='3' style='padding:10px 12px;background:#f1f5f9;"
                f"font-weight:700;border-top:2px solid #e5e7eb;color:#1f2937'>"
                f"{sub_label}"
                f"<span style='float:right;color:{sub_color}'>{sub_score}%</span>"
                f"</td></tr>"
            )
            for obj, obj_df in sub_df.groupby("data_object", dropna=False):
                obj_score = round(float(obj_df["pass_ratio"].mean()) * 100, 1)
                color = "#009639" if obj_score >= 90 else "#F59E0B" if obj_score >= 75 else "#EF4444"
                obj_fails = int((obj_df["status"] == "FAIL").sum())
                obj_label = str(obj) if pd.notna(obj) and str(obj) != "nan" else "(non classe)"
                sub_rows += (
                    f"<tr>"
                    f"<td style='padding:6px 12px 6px 28px;border-bottom:1px solid #f0f0f0'>"
                    f"{obj_label}</td>"
                    f"<td style='padding:6px 12px;border-bottom:1px solid #f0f0f0;"
                    f"color:{color};font-weight:700;text-align:right'>{obj_score}%</td>"
                    f"<td style='padding:6px 12px;border-bottom:1px solid #f0f0f0;"
                    f"text-align:right;color:#6b7280;font-size:12px'>"
                    f"{obj_fails} echec(s)</td>"
                    f"</tr>"
                )

        # Dimension scores
        dim_rows = ""
        if "dimension" in merged.columns:
            dim_grouped = (
                merged.groupby("dimension")
                .agg(score=("pass_ratio", "mean"),
                     n_rules=("pass_ratio", "size"))
                .reset_index()
                .sort_values("score")
            )
            for _, d in dim_grouped.iterrows():
                dim_score = round(float(d["score"]) * 100, 1)
                color = "#009639" if dim_score >= 90 else "#F59E0B" if dim_score >= 75 else "#EF4444"
                dim_rows += (
                    f"<tr>"
                    f"<td style='padding:7px 12px;border-bottom:1px solid #f0f0f0'>"
                    f"{_dim_fr(d['dimension'])}</td>"
                    f"<td style='padding:7px 12px;border-bottom:1px solid #f0f0f0;"
                    f"color:{color};font-weight:700;text-align:right'>{dim_score}%</td>"
                    f"<td style='padding:7px 12px;border-bottom:1px solid #f0f0f0;"
                    f"text-align:right;color:#6b7280;font-size:12px'>"
                    f"{int(d['n_rules'])} regle(s)</td>"
                    f"</tr>"
                )

        # Rules with high anomalies — top 15 worst rules by pass_ratio,
        # filtered on FAIL/WARN, with severity badge
        anomaly_rows = ""
        bad = merged[merged["status"].isin(["FAIL", "WARN"])].copy()
        if "severity" in bad.columns:
            sev_order = {"critical": 0, "warning": 1, "info": 2}
            bad["_sev_rank"] = bad["severity"].map(sev_order).fillna(3)
            bad = bad.sort_values(["_sev_rank", "pass_ratio"]).head(15)
        else:
            bad = bad.sort_values("pass_ratio").head(15)

        # Deep-link helper: each row links straight to "Vue Lignes en
        # Échec" with the table, attribute and dimension already
        # selected.  See app.py `_stash_deep_link_from_url` and
        # `_route_deep_link` for the receiving end.
        from urllib.parse import quote_plus as _q
        from html import escape as _hesc

        def _deep_link(tbl: str, col: str, dim: str, dom: str) -> str:
            base = (Config.PLATFORM_URL or "").rstrip("/")
            # HTML-escape the URL — same rationale as the per-scan email.
            # Strict email clients truncate href values at the first raw
            # `&`, which silently breaks every parameter after `domain=`
            # for any domain containing an ampersand
            # (e.g. Maintenance & Fiabilité).
            url = (
                f"{base}/?nav=lignes"
                f"&domain={_q(dom or '')}"
                f"&table={_q(tbl or '')}"
                f"&column={_q(col or '')}"
                f"&dimension={_q(dim or '')}"
            )
            return _hesc(url, quote=True)

        for _, r in bad.iterrows():
            sev = str(r.get("severity", "warning")).lower()
            if sev == "critical":
                sev_color, sev_bg, sev_label = "#EF4444", "#FEF2F2", "CRITIQUE"
            elif sev == "warning":
                sev_color, sev_bg, sev_label = "#F59E0B", "#FFFBEB", "ALERTE"
            else:
                sev_color, sev_bg, sev_label = "#0054A6", "#EFF6FF", "INFO"
            rule_score = round(float(r.get("pass_ratio", 0)) * 100, 1)
            score_col = "#EF4444" if rule_score < 75 else "#F59E0B"
            rule_lbl = str(r.get("rule_name") or r.get("rule_type") or "-")
            failed = int(r.get("failed_count", 0) or 0)
            _tbl  = str(r.get("table_name", "") or "")
            _col_ = str(r.get("column_name", "") or "")
            _dim  = str(r.get("dimension", "") or "")
            _dobj = str(r.get("data_object", "") or "—")
            _link = _deep_link(_tbl, _col_, _dim, domain_name)
            _A = (
                f"<a href='{_link}' "
                f"style='color:inherit;text-decoration:none;display:block'>"
            )
            _AC = "</a>"
            anomaly_rows += (
                f"<tr style='cursor:pointer'>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;"
                f"font-weight:600;font-size:12px'>{_A}{_tbl}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;font-size:12px;"
                f"color:#475569'>{_A}{_dobj}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;font-size:12px'>"
                f"{_A}{_col_}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;font-size:12px'>"
                f"{_A}{_dim_fr(_dim)}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;font-size:12px;"
                f"color:#475569'>{_A}{rule_lbl}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;"
                f"color:{score_col};font-weight:700;text-align:right'>{_A}{rule_score}%{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;"
                f"text-align:right;color:#6b7280;font-size:12px'>{_A}{failed}{_AC}</td>"
                f"<td style='padding:7px 10px;border-bottom:1px solid #f0f0f0;text-align:center'>"
                f"<span style='background:{sev_bg};color:{sev_color};"
                f"padding:2px 8px;font-size:10px;font-weight:700;"
                f"border:1px solid {sev_color}33;letter-spacing:.04em'>"
                f"{sev_label}</span></td>"
                f"</tr>"
            )
        if not anomaly_rows:
            anomaly_rows = (
                "<tr><td colspan='8' style='padding:14px;text-align:center;"
                "color:#009639;font-weight:600'>"
                "Aucune anomalie detectee sur ce domaine.</td></tr>"
            )

        return f"""<html><body style='font-family:Arial,sans-serif;color:#1f2937;margin:0;padding:0;background:#f5f5f5'>
<div style='max-width:760px;margin:auto;background:#fff'>

  <div style='background:#009639;padding:20px 28px'>
    <h2 style='color:#fff;margin:0;font-size:1.25rem;letter-spacing:.3px'>
    Rapport Data Quality
    </h2>
    <p style='color:#d1fae5;margin:6px 0 0;font-size:.85rem'>
      Rapport hebdomadaire de qualite des donnees &middot;
      {datetime.now().strftime('%d/%m/%Y')}
    </p>
  </div>

  <div style='padding:26px 28px;border:1px solid #e5e7eb;border-top:none'>

    <p style='margin-top:0;font-size:15px'>
      Bonjour <strong>{recipient_name or recipient_role}</strong>,
    </p>
    <p style='font-size:14px;line-height:1.55'>
      Voici votre rapport hebdomadaire de qualite pour le domaine
      <strong>{domain_name}</strong>. Ce rapport presente le score global du
      domaine, la sante des sous-domaines et objets de donnees, ainsi que les
      regles presentant des anomalies importantes et leur severite. En tant que
      <strong>{recipient_role}</strong> de ce domaine, vous etes destinataire de
      cette synthese hebdomadaire.
    </p>

    <div style='background:#f9fafb;border:1px solid #e5e7eb;border-radius:8px;
                padding:20px 22px;margin:18px 0 22px;display:flex;gap:28px;
                flex-wrap:wrap;align-items:center'>
      <div style='text-align:center;min-width:120px;border-right:1px solid #e5e7eb;
                  padding-right:24px'>
        <div style='font-size:2.2rem;font-weight:800;color:{score_color};line-height:1'>
          {score}%
        </div>
        <div style='font-size:.72rem;color:#6b7280;margin-top:4px;
                    text-transform:uppercase;letter-spacing:.05em'>
          Score du domaine
        </div>
        <div style='font-size:.75rem;color:{score_color};margin-top:6px;
                    font-weight:600'>{health_label}</div>
      </div>
      <div style='display:flex;gap:20px;flex-wrap:wrap'>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#0054A6'>{n_tables}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Tables</div>
        </div>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#1f2937'>{total}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Regles</div>
        </div>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#009639'>{n_pass}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Reussis</div>
        </div>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#F59E0B'>{n_warn}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Alertes</div>
        </div>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#EF4444'>{n_fail}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Echecs</div>
        </div>
        <div style='text-align:center'>
          <div style='font-size:1.3rem;font-weight:700;color:#EF4444'>{n_crit}</div>
          <div style='font-size:.7rem;color:#6b7280;text-transform:uppercase'>Critiques</div>
        </div>
      </div>
    </div>

    <h3 style='font-size:.95rem;margin:22px 0 8px;color:#1f2937;
               border-left:3px solid #009639;padding-left:10px'>
      Sous-domaines et objets de donnees
    </h3>
    <table style='width:100%;border-collapse:collapse;font-size:13px'>
      <tbody>{sub_rows}</tbody>
    </table>

    <h3 style='font-size:.95rem;margin:24px 0 8px;color:#1f2937;
               border-left:3px solid #009639;padding-left:10px'>
      Scores par dimension qualite
    </h3>
    <table style='width:100%;border-collapse:collapse;font-size:13px'>
      <thead>
        <tr style='background:#f1f5f9'>
          <th style='padding:9px 12px;text-align:left;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Dimension</th>
          <th style='padding:9px 12px;text-align:right;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Score</th>
          <th style='padding:9px 12px;text-align:right;color:#475569;
                     font-size:.72rem;text-transform:uppercase'>Regles</th>
        </tr>
      </thead>
      <tbody>{dim_rows}</tbody>
    </table>

    <h3 style='font-size:.95rem;margin:24px 0 8px;color:#1f2937;
               border-left:3px solid #EF4444;padding-left:10px'>
      Regles avec anomalies elevees
    </h3>
    <p style='font-size:12.5px;color:#6b7280;margin:0 0 10px'>
      Top 15 des regles en echec triees par severite puis par score croissant.
      Cliquez sur une ligne pour ouvrir directement le detail des lignes en echec.
    </p>
    <table style='width:100%;border-collapse:collapse;font-size:12px'>
      <thead>
        <tr style='background:#f1f5f9'>
          <th style='padding:8px 10px;text-align:left;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Table</th>
          <th style='padding:8px 10px;text-align:left;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Objet de donnees</th>
          <th style='padding:8px 10px;text-align:left;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Colonne</th>
          <th style='padding:8px 10px;text-align:left;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Dimension</th>
          <th style='padding:8px 10px;text-align:left;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Regle</th>
          <th style='padding:8px 10px;text-align:right;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Score</th>
          <th style='padding:8px 10px;text-align:right;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Lignes KO</th>
          <th style='padding:8px 10px;text-align:center;color:#475569;
                     font-size:.7rem;text-transform:uppercase'>Severite</th>
        </tr>
      </thead>
      <tbody>{anomaly_rows}</tbody>
    </table>

    <p style='background:#eff6ff;border-left:4px solid #0054A6;padding:12px 16px;
              margin:24px 0 0;font-size:13px;color:#1f2937'>
      Connectez-vous a la plateforme pour consulter le detail des lignes en
      erreur et declencher des corrections.
    </p>

    <p style='margin-top:18px'>
      <a href='{Config.PLATFORM_URL}' style='background:#009639;color:#fff;
         padding:11px 22px;border-radius:6px;text-decoration:none;font-weight:600;
         display:inline-block;font-size:13.5px'>
         Ouvrir la plateforme DQ
      </a>
    </p>

  </div>

  <div style='padding:14px 28px;background:#f9fafb;border:1px solid #e5e7eb;
              border-top:none;font-size:.72rem;color:#9ca3af'>
    OCP Group &middot; Mining Division &middot; Message genere automatiquement.
    Ne pas repondre a cet email.
  </div>

</div></body></html>"""

    # ── Helpers ────────────────────────────────────────────────────────────

    def _lookup_steward(
        self, table_name: str, tables_meta: Optional[pd.DataFrame],
    ) -> str:
        if tables_meta is None or tables_meta.empty:
            return ""
        match = tables_meta[tables_meta["table_name"] == table_name]
        if match.empty or "steward_email" not in match.columns:
            return ""
        return str(match.iloc[0]["steward_email"])

    def _make_log_entry(
        self,
        result: Dict[str, Any],
        steward_email: str,
        delivered: int,
        error: str = "",
        trigger_event: str = "scan_complete",
    ) -> Dict[str, Any]:
        return {
            "alert_id":       str(uuid.uuid4()),
            "sent_at":        datetime.now().isoformat(),
            "alert_type":     "auto",
            "trigger_event":  trigger_event,
            "run_id":         result.get("run_id", ""),
            "table_name":     result.get("table_name", ""),
            "column_name":    result.get("column_name", ""),
            "dimension":      result.get("dimension", ""),
            "rule_type":      result.get("rule_type", ""),
            "severity":       result.get("severity", ""),
            "pass_ratio":     result.get("pass_ratio", 0.0),
            "failed_count":   result.get("failed_count", 0),
            "status":         result.get("status", ""),
            "steward_email":  steward_email,
            "smtp_delivered": delivered,
            "error_message":  error,
        }