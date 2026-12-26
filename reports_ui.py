"""Stored daily and weekly report downloads, separate from live slate loading."""

import io
from datetime import datetime

import pandas as pd
import streamlit as st
import nfl_scope

from daily_reports import ET, SPORTS, bundle_zip, load_archive, load_archives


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
            if sport in ("NFL", "CFB") and f"{sport} Scope" in frame:
                import cfb_data
                filters, matches = ((cfb_data.SCOPE_FILTERS, cfb_data.scope_matches) if sport == "CFB"
                                    else (nfl_scope.FILTERS, nfl_scope.matches))
                selection = st.selectbox("Game Scope", filters, key=f"{sport.lower()}-scope-{kind}")
                if selection != "All":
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
            with st.expander("Collection Health"):
                health = pd.read_csv(io.StringIO(bundle["files"]["collection_health.csv"]))
                st.dataframe(health, hide_index=True, width="stretch")
