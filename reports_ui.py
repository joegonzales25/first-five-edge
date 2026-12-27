"""Stored daily and weekly report downloads, separate from live slate loading."""

import io
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st
import nfl_scope

from daily_reports import ET, SPORTS, bundle_zip, load_archive, load_archives, collect_sport, csv_text
from projection_reporting import projection_detail, matched_projections, performance_summary
from projection_reporting import SPORTS as REVIEW_SPORTS


@st.cache_data(ttl=300, max_entries=5)
def stored_projections(sport):
    records, _ = collect_sport(sport, model_only=True)
    return projection_detail(pd.DataFrame(records))


def performance_view(sport):
    view = st.segmented_control(
        "Report", ["Model Performance", "Model Results", "Model vs Market"],
        default="Model Performance", key=f"{sport.lower()}_performance_report_view")
    if view == "Model Performance":
        render_projection_report(sport)
    return view


def render_projection_report(sport):
    try:
        detail = stored_projections(sport)
    except Exception:
        st.error("Stored projections are unavailable.")
        return
    window = st.selectbox("Report Window", ["Last 30", "Last 7", "All", "Custom"], key=f"{sport}-projection-window")
    end = datetime.now(ET).date()
    start = end - timedelta(days=6 if window == "Last 7" else 29)
    if window == "Custom":
        dates = st.date_input("Slate dates (ET)", (start, end), key=f"{sport}-projection-range")
        if len(dates) != 2:
            return
        start, end = dates
    if window != "All":
        detail = detail.loc[detail["Slate"].between(str(start), str(end))]
    if sport in ("NFL", "CFB"):
        import cfb_data
        filters, matches = ((cfb_data.SCOPE_FILTERS, cfb_data.scope_matches) if sport == "CFB"
                            else (nfl_scope.FILTERS, nfl_scope.matches))
        scope = st.selectbox("Game Scope", filters, key=f"{sport}-projection-scope")
        if scope != "All":
            detail = detail.loc[detail["Game Scope"].map(lambda value: matches(value, scope))]
    if detail.empty:
        st.info("No graded projections in this period.")
        return
    st.caption("Hits meet or exceed the projected margin or total. Winner % excludes ties. "
               "MAE is average absolute error in points. Bias is projection minus actual (home minus away for margins).")
    paired = matched_projections(detail)
    for title, rows, slug in (("Model Performance", detail, "model_performance"),
                              ("Model vs Challenger", paired, "model_vs_challenger")):
        st.markdown(f"#### {title}")
        if rows.empty:
            st.info("No matched projections in this period.")
            continue
        summary = performance_summary(rows)
        st.dataframe(summary, hide_index=True, width="stretch")
        with st.expander(f"{title} details"):
            st.dataframe(rows, hide_index=True, width="stretch")
            for name, data in (("Summary", summary), ("Detail", rows)):
                filename = f"{sport.lower()}_{slug}_{name.lower()}.csv"
                st.download_button(f"Download {name} CSV", csv_text(data), filename, "text/csv",
                                   icon=":material/download:", key=filename)


@st.cache_data(ttl=300)
def archived_reports():
    return load_archives()


@st.cache_data(ttl=300, max_entries=16)
def archived_bundle(report_date, kind):
    return load_archive(report_date, kind)


def render_reports():
    st.title("Model Reports")
    if st.button("Refresh Reports", icon=":material/refresh:"):
        archived_reports.clear()
        archived_bundle.clear()
    try:
        archives = archived_reports()
    except Exception:
        st.error("Report archive is unavailable.")
        return
    if not archives:
        st.info("No archived reports yet. Run the Daily Model Monitoring workflow in GitHub Actions.")
        st.link_button("Open Reporting Workflow", "https://github.com/joegonzales25/first-five-edge/actions/workflows/daily-monitoring.yml", icon=":material/open_in_new:")
        return
    report_date = st.selectbox("Report Date (ET)", sorted({r["report_date"] for r in archives}, reverse=True))
    for kind, tab in zip(("Daily", "Weekly"), st.tabs(["Daily", "Weekly"])):
        with tab:
            selected = next((r for r in archives if r["report_date"] == report_date and r["kind"] == kind), None)
            if not selected:
                st.info(f"No {kind.lower()} report for this date.")
                continue
            try:
                bundle = archived_bundle(report_date, kind)
            except Exception:
                st.error("Report package is unavailable.")
                continue
            if not bundle:
                st.info("Report package is unavailable.")
                continue
            if bundle.get("partial"):
                st.warning("Some sport histories were unavailable. See Collection Health.")
            st.caption(f"Slate dates: {bundle['start']} through {bundle['end']}")
            st.caption(f"Generated: {datetime.fromisoformat(bundle['generated_at']).astimezone(ET).strftime('%m/%d/%Y, %I:%M %p ET')}")
            st.download_button(f"Download {kind} Package", bundle_zip(bundle),
                               file_name=f"{kind.lower()}-{report_date}.zip", mime="application/zip",
                               icon=":material/download:", key=f"package-{kind}")
            if "turso_usage.csv" in bundle["files"]:
                with st.expander("Turso usage at generation (current billing cycle)"):
                    st.dataframe(pd.read_csv(io.StringIO(bundle["files"]["turso_usage.csv"])), hide_index=True)
            sport = st.selectbox("Sport", ["All", *SPORTS], key=f"sport-{kind}")
            filename = "combined.csv" if sport == "All" else f"{sport.lower()}.csv"
            results = bundle["files"][filename]
            text = bundle["files"]["period_summary.csv"]
            frame = pd.read_csv(io.StringIO(text)) if text.strip() else pd.DataFrame()
            selection = "All"
            if sport in ("NFL", "CFB") and (f"{sport} Scope" in frame or "period_model_performance.csv" in bundle["files"]):
                import cfb_data
                filters, matches = ((cfb_data.SCOPE_FILTERS, cfb_data.scope_matches) if sport == "CFB"
                                    else (nfl_scope.FILTERS, nfl_scope.matches))
                selection = st.selectbox("Game Scope", filters, key=f"{sport.lower()}-scope-{kind}")
                if selection != "All":
                    if f"{sport} Scope" in frame:
                        frame = frame.loc[frame[f"{sport} Scope"].map(lambda value: matches(value, selection))]
                    rows = pd.read_csv(io.StringIO(results), dtype=str, keep_default_na=False)
                    results = rows.loc[rows["Game Scope"].map(lambda value: matches(value, selection))].to_csv(index=False)
            st.download_button("Download Results CSV", results,
                               file_name=f"{kind.lower()}-{report_date}-{filename}", mime="text/csv",
                               icon=":material/download:", key=f"results-{kind}")
            if not frame.empty:
                st.dataframe(frame if sport == "All" else frame.loc[frame["Sport"] == sport], hide_index=True, width="stretch")
            else:
                st.info("No tracked records in this period.")
            if kind == "Weekly" and "period_model_performance.csv" in bundle["files"]:
                st.markdown("#### Weekly Review")
                if "executive_summary.md" in bundle["files"] and (sport == "All" or sport in REVIEW_SPORTS):
                    if selection == "All":
                        for league in REVIEW_SPORTS if sport == "All" else (sport,):
                            with st.expander(f"{league} weekly review"):
                                st.markdown(bundle["files"][f"review_{league.lower()}.md"])
                        if sport == "All":
                            with st.expander("Consolidated Executive Summary"):
                                st.markdown(bundle["files"]["executive_summary.md"])
                    else:
                        st.caption("Written weekly reviews cover all game scopes.")
                    if "decision_factors.csv" in bundle["files"]:
                        factors = pd.read_csv(io.StringIO(bundle["files"]["decision_factors.csv"]),
                                              dtype=str, keep_default_na=False)
                        if sport != "All":
                            factors = factors.loc[factors["Sport"].eq(sport)]
                        if selection != "All":
                            factors = factors.loc[factors["Game Scope"].map(lambda value: matches(value, selection))]
                        if not factors.empty:
                            with st.expander("Decision factors | Completed week"):
                                st.dataframe(factors, hide_index=True, width="stretch")
                                st.download_button("Download Decision Factors CSV", factors.to_csv(index=False),
                                                   f"{sport}-{report_date}-factors.csv", "text/csv", key="weekly-factors")
                    if sport in ("All", "NFL", "CFB") and "football_penalties.csv" in bundle["files"]:
                        penalties = pd.read_csv(io.StringIO(bundle["files"]["football_penalties.csv"]),
                                                dtype=str, keep_default_na=False)
                        if sport != "All":
                            penalties = penalties.loc[penalties["Sport"].eq(sport)]
                        if selection != "All":
                            penalties = penalties.loc[penalties["Game Scope"].map(lambda value: matches(value, selection))]
                        if not penalties.empty:
                            with st.expander("Football penalties | Completed week"):
                                st.dataframe(penalties, hide_index=True, width="stretch")
                                st.download_button("Download Penalties CSV", penalties.to_csv(index=False),
                                                   f"{sport}-{report_date}-penalties.csv", "text/csv", key="weekly-penalties")
                    st.markdown("#### Report tables")
                window = st.selectbox("Review Window", ["Completed week", "Rolling 30", "Season"])
                prefix = {"Completed week": "period", "Rolling 30": "rolling_30", "Season": "season"}[window]
                for title in ("Model Performance", "Model vs Market", "Model vs Challenger"):
                    with st.expander(title):
                        name = prefix + "_" + title.lower().replace(" ", "_") + ".csv"
                        content = bundle["files"][name]
                        data = pd.read_csv(io.StringIO(content), keep_default_na=False) if content.strip() else pd.DataFrame()
                        if not data.empty and sport != "All":
                            data = data.loc[data["Sport"].eq(sport)]
                            if selection != "All":
                                column = "Game Scope" if "Game Scope" in data else f"{sport} Scope"
                                if column in data:
                                    data = data.loc[data[column].map(lambda value: matches(value, selection))]
                        if data.empty:
                            st.info("No results for this selection.")
                        else:
                            st.dataframe(data, hide_index=True, width="stretch")
                            st.download_button(f"Download {title} CSV", data.to_csv(index=False),
                                               f"{sport}-{report_date}-{name}", "text/csv", key=name)
            with st.expander("Collection Health"):
                health = pd.read_csv(io.StringIO(bundle["files"]["collection_health.csv"]))
                st.dataframe(health, hide_index=True, width="stretch")
