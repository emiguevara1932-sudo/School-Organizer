"""Web version of the organizer, made with Streamlit. Usage: streamlit run app.py
Same agent as the Tkinter version: data.py and agent.py are used unchanged.

How it works: Streamlit runs this whole script from top to bottom every time the user touches a
widget. The tables the user edits are the agent's sensors; every run builds the data from them and
calls agent.plan() again (utility-based agent + A* search), so the plan is always up to date.
The data lives in st.session_state (one copy per browser tab); data.json is only the starting example."""
import json
import os
import tempfile
from datetime import datetime, timedelta

import pandas as pd
import streamlit as st

import agent
import data as dm

PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data.json")
LETTERS = "MTWRFSU"  # Monday ... Sunday (R = Thursday, U = Sunday)
COLORS = {"class": "#9ec5fe", "task": "#ffc078", "study": "#8ce99a", "rule": "#dee2e6",
          "event": "#ff8787", "past": "#f1f3f5", "": "#ffffff"}
LEGEND = {"class": "Class", "task": "Task/project", "study": "Study outside class",
          "rule": "Fixed rule", "event": "Unexpected event"}

st.set_page_config(page_title="School organizer", page_icon="📚", layout="wide")


# ---------- data <-> tables ----------
def tables_from(d):
    """The four editable tables, built from a Data object."""
    return {
        "subjects": pd.DataFrame([(s.name, s.weekly_hours) for s in d.subjects],
                                 columns=["Subject", "Weekly hours"]),
        "classes": pd.DataFrame([(c.subject, dm.DAYS[c.day], c.start, c.end) for c in d.classes],
                                columns=["Subject", "Day", "Start", "End"]),
        "rules": pd.DataFrame([(r.activity, "".join(LETTERS[x] for x in sorted(r.days)), r.start, r.end)
                               for r in d.rules], columns=["Activity", "Days", "Start", "End"]),
        "tasks": pd.DataFrame([(t.name, t.subject, t.due, t.hours, t.weight, t.difficulty) for t in d.tasks],
                              columns=["Task", "Subject", "Due", "Hours", "Weight", "Difficulty"]),
    }


def load_into_state(d):
    """Puts a Data object in session_state. The version number gives the tables new keys,
    so Streamlit forgets the old edits and shows the new data."""
    st.session_state.tables = tables_from(d)
    st.session_state.events = d.events
    st.session_state.version = st.session_state.get("version", 0) + 1


def check_time(text):
    h, m = map(int, str(text).split(":"))
    if not (0 <= h <= 23 and 0 <= m <= 59):
        raise ValueError
    return f"{h:02d}:{m:02d}"


def rows(df):
    """Rows of an edited table, skipping rows the user left completely empty."""
    for i, r in df.iterrows():
        if not all(pd.isna(v) or str(v).strip() == "" for v in r):
            yield i + 1, r


def build_data(ed):
    """Turns the edited tables into a Data object. Rows with mistakes are left out and reported."""
    d, errors = dm.Data(events=list(st.session_state.events)), []

    for n, r in rows(ed["subjects"]):
        name = str(r["Subject"] or "").strip()
        try:
            hours = float(r["Weekly hours"])
            assert name and hours > 0 and name not in [s.name for s in d.subjects]
        except (TypeError, ValueError, AssertionError):
            errors.append(f"Subjects, row {n}: needs a new name and weekly hours above 0.")
            continue
        d.subjects.append(dm.Subject(name, hours))
    names = [s.name for s in d.subjects]

    for n, r in rows(ed["classes"]):
        try:
            assert r["Subject"] in names and r["Day"] in dm.DAYS
            start, end = check_time(r["Start"]), check_time(r["End"])
            assert end > start
        except (TypeError, ValueError, AssertionError):
            errors.append(f"Classes, row {n}: pick a subject and a day; times HH:MM, end after start.")
            continue
        d.classes.append(dm.ClassSession(r["Subject"], dm.DAYS.index(r["Day"]), start, end))

    for n, r in rows(ed["rules"]):
        try:
            days = sorted({LETTERS.index(c) for c in str(r["Days"]).upper() if c in LETTERS})
            start, end = check_time(r["Start"]), check_time(r["End"])
            assert str(r["Activity"] or "").strip() and days and start != end
        except (TypeError, ValueError, AssertionError):
            errors.append(f"Rules, row {n}: activity, days as letters (MTWRFSU), times HH:MM that are not equal.")
            continue
        d.rules.append(dm.Rule(str(r["Activity"]).strip(), days, start, end))

    for n, r in rows(ed["tasks"]):
        try:
            diff = 0.5 if pd.isna(r["Difficulty"]) else float(r["Difficulty"])
            t = dm.Task(str(r["Task"]).strip(), r["Subject"], str(r["Due"]).strip(), int(r["Hours"]),
                        float(r["Weight"]), diff)
            t.due_dt  # checks the date format
            assert t.name and t.subject in names and t.hours > 0
            assert 0 <= t.weight <= 1 and 0 <= t.difficulty <= 1
        except (TypeError, ValueError, AssertionError):
            errors.append(f"Tasks, row {n}: name, existing subject, due YYYY-MM-DD HH:MM, "
                          "whole hours > 0, weight and difficulty between 0 and 1.")
            continue
        d.tasks.append(t)
    return d, errors


# ---------- first run of this browser tab: load the example ----------
if "tables" not in st.session_state:
    load_into_state(dm.load(PATH))
v = st.session_state.version

# ---------- sidebar: when to plan from, and the data file ----------
with st.sidebar:
    st.header("📚 School organizer")
    st.caption("Utility-based agent + A* search")
    if "now" not in st.session_state:
        try:  # ?now=2026-11-23 07:00 in the URL fixes "now", like python gui.py "2026-11-23 07:00"
            st.session_state.now = datetime.strptime(st.query_params["now"], dm.FMT)
        except (KeyError, ValueError):
            st.session_state.now = datetime.now().replace(minute=0, second=0, microsecond=0)
    day = st.date_input("Plan from (day)", st.session_state.now.date())
    time = st.time_input("Plan from (hour)", st.session_state.now.time(), step=3600)
    since = datetime.combine(day, time)

    st.divider()
    st.subheader("Your data")
    st.caption("The data lives in this browser tab. Download it to keep it, upload it to continue later.")
    up = st.file_uploader("Upload data.json", type="json")
    if up is not None and st.session_state.get("uploaded") != up.file_id:
        st.session_state.uploaded = up.file_id
        with tempfile.NamedTemporaryFile(suffix=".json", delete=False) as f:  # dm.load reads a path
            f.write(up.getvalue())
        try:
            load_into_state(dm.load(f.name))
            st.rerun()
        except (ValueError, TypeError, KeyError):
            st.error("That file is not an organizer data.json.")
        finally:
            os.remove(f.name)
    if st.button("Reset to the example"):
        load_into_state(dm.load(PATH))
        st.rerun()

# ---------- tabs ----------
tab1, tab2, tab3, tab4, tab5 = st.tabs(["1. Subjects and classes", "2. Rules", "3. Tasks and projects",
                                        "4. Schedule", "5. How the plan was made"])
T = st.session_state.tables
cfg = st.column_config
ed = {}

with tab1:
    st.info("**Weekly hours** = all the time for the subject (class + outside class). Mathematics 10 h with "
            "3 classes of 2 h = 6 h of class + a study goal of 4 h. Tasks of a subject use its study goal "
            "first: a 6 h project takes those 4 h plus 2 h extra, not 4 + 6.")
    st.caption("Edit a cell to change it, use the last empty row to add one, select rows and press 🗑 to delete.")
    left, right = st.columns([2, 3])
    with left:
        st.subheader("Subjects")
        ed["subjects"] = st.data_editor(
            T["subjects"], key=f"subjects{v}", num_rows="dynamic", width="stretch",
            column_config={"Weekly hours": cfg.NumberColumn(min_value=0.5, step=0.5)})
    names = [str(x).strip() for x in ed["subjects"]["Subject"].dropna() if str(x).strip()]
    with right:
        st.subheader("Classes (one row per session)")
        ed["classes"] = st.data_editor(
            T["classes"], key=f"classes{v}", num_rows="dynamic", width="stretch",
            column_config={"Subject": cfg.SelectboxColumn(options=names, required=True),
                           "Day": cfg.SelectboxColumn(options=dm.DAYS, required=True),
                           "Start": cfg.TextColumn(help="HH:MM, e.g. 09:00"),
                           "End": cfg.TextColumn(help="HH:MM, e.g. 11:00")})

with tab2:
    st.info("Days as letters: **M T W R F S U** (R = Thursday, U = Sunday). "
            "If the end is before the start, it crosses midnight (sleep 23:00 to 07:00).")
    ed["rules"] = st.data_editor(
        T["rules"], key=f"rules{v}", num_rows="dynamic", width="stretch",
        column_config={"Days": cfg.TextColumn(help="For example MTWRF"),
                       "Start": cfg.TextColumn(help="HH:MM"), "End": cfg.TextColumn(help="HH:MM")})

with tab3:
    st.subheader("Homework, labs and projects")
    ed["tasks"] = st.data_editor(
        T["tasks"], key=f"tasks{v}", num_rows="dynamic", width="stretch",
        column_config={"Subject": cfg.SelectboxColumn(options=names, required=True),
                       "Due": cfg.TextColumn(help="YYYY-MM-DD HH:MM"),
                       "Hours": cfg.NumberColumn(min_value=1, step=1, help="Estimated hours"),
                       "Weight": cfg.NumberColumn(min_value=0.0, max_value=1.0, step=0.05,
                                                  help="Share of the final grade (0-1)"),
                       "Difficulty": cfg.NumberColumn(min_value=0.0, max_value=1.0, step=0.1)})

# ---------- agent loop: perceive (tables) -> plan (utility + A*) -> act (schedule) ----------
d, errors = build_data(ed)
blocks = dm.free_blocks(d, since)
plan = agent.plan(d, blocks)
busy = dm.busy_blocks(d, since)
json_out = json.dumps(dm.asdict(d), ensure_ascii=False, indent=2)
st.sidebar.download_button("⬇ Download data.json", json_out, "data.json", "application/json")

for tab in (tab1, tab2, tab3):
    with tab:
        for e in errors:
            st.error(e + " That row is left out of the plan.")

with tab1:
    st.subheader("Hours per subject")
    st.dataframe(pd.DataFrame([(s, r["total"], r["class"], r["goal"]) for s, r in dm.hour_budget(d).items()],
                              columns=["Subject", "Weekly hours", "Class hours", "Study goal = weekly - class"]),
                 hide_index=True, width="stretch")


def when(x):
    return f"{dm.DAYS[x.weekday()][:3]} {x:%d %H:%M}" if x else "does not fit"


with tab4:
    late = sum(plan.late_hours.values())
    search = (f"{plan.nodes} of {plan.states}" if plan.searched else f"> {agent.MAX_ASTAR_TASKS} tasks")
    c = st.columns(5)
    c[0].metric("Tasks", len(plan.order))
    c[1].metric("Hours late", late)
    c[2].metric("Total cost", f"{plan.cost:.2f}")
    c[3].metric("A* states expanded", search, help="If there are too many tasks, the order is by utility only.")
    c[4].metric("Free hours (7 days)", len(blocks))
    st.caption(f"Plan from {since:%A %Y-%m-%d %H:%M} · computed in {plan.ms:.1f} ms")

    needed = sum(max(r["goal"], r["tasks"]) for r in dm.hour_budget(d).values())
    notes = dm.overlaps(d)
    if needed > len(blocks):
        notes.insert(0, f"You need {needed:.0f} h outside class but only have {len(blocks)} free hours.")
    for n in notes:
        st.warning(n)
    if late:
        st.error(f"{late} hours of work end after their due date. Look at step 2 in tab 5.")

    # The week as an HTML table: one row per hour, one column per day.
    day0 = since.replace(hour=0, minute=0, second=0, microsecond=0)
    head = "".join(f"<th>{dm.DAYS[(day0 + timedelta(days=k)).weekday()]} "
                   f"{(day0 + timedelta(days=k)).day}</th>" for k in range(7))
    body = []
    for h in range(24):
        cells = []
        for k in range(7):
            b = day0 + timedelta(days=k, hours=h)
            if b < dm.week_start(since):
                label, kind = busy.get(b, ("", ""))[0], "past"
            elif b in busy:
                label, kind = busy[b]
            else:
                label, kind, _ = plan.assignment.get(b, ("", "", ""))
            cells.append(f'<td style="background:{COLORS[kind]}" title="{label}">{label}</td>')
        body.append(f"<tr><th>{h:02d}:00</th>{''.join(cells)}</tr>")
    legend = " ".join(f'<span style="background:{COLORS[k]};padding:2px 8px;border-radius:4px;'
                      f'color:#212529">{t}</span>' for k, t in LEGEND.items())
    st.markdown(f"""<style>
.week {{border-collapse:collapse;width:100%;table-layout:fixed;font-size:12px;color:#212529}}
.week th {{background:#f8f9fa;padding:4px;border:1px solid #dee2e6}}
.week td {{border:1px solid #dee2e6;padding:3px 5px;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}}
.week tr th:first-child {{width:52px}}
</style><p>{legend}</p>
<div style="overflow-x:auto"><table class="week"><tr><th></th>{head}</tr>{''.join(body)}</table></div>""",
                unsafe_allow_html=True)

    with st.expander("⚡ Something came up (unexpected event)"):
        with st.form("event", clear_on_submit=True):
            c = st.columns(3)
            e_day = c[0].date_input("Day", since.date())
            e_start = c[1].number_input("From hour", 0, 23, 16)
            e_end = c[2].number_input("To hour", 1, 24, 20)
            if st.form_submit_button("Add and re-plan"):
                start = datetime.combine(e_day, datetime.min.time()) + timedelta(hours=e_start)
                end = datetime.combine(e_day, datetime.min.time()) + timedelta(hours=e_end)
                if end <= start:
                    st.error("The event must end after it starts.")
                else:
                    if end <= since or start >= since + timedelta(days=7):
                        st.warning("That event is outside the 7 days shown, so it does not change the plan.")
                    st.session_state.events.append(dm.Event(start.strftime(dm.FMT), end.strftime(dm.FMT)))
                    st.rerun()
        if st.session_state.events:
            st.write("Events: " + ", ".join(f"{e.start} → {e.end[11:]}" for e in st.session_state.events))
            if st.button("Clear events"):
                st.session_state.events = []
                st.rerun()

with tab5:
    st.markdown(
        "**Step 1.** The utility-based agent rates each task: "
        "$U = 0.4\\,\\text{weight} + 0.5\\,\\text{urgency} + 0.1\\,\\text{difficulty}$ (urgency = hours / free hours before the due date).  \n"
        "**Step 2.** A* searches the order of tasks with the lowest cost, where "
        "$\\text{cost} = U \\times (\\text{hour it finishes} + 10 \\times \\text{late hours})$. "
        "High-U tasks want to go early, but A* only moves them ahead if no other deadline is missed.  \n"
        "**Step 3.** The free hours left become study time, after tasks use up each subject's study goal.")
    u_of = {t.name: u for t, u, _ in plan.utilities}

    st.subheader("Step 1 · Utility-based agent: what each task is worth")
    st.dataframe(pd.DataFrame(
        [(t.name + (" ⚠ not enough time" if urg > 1 else ""), t.subject, t.due, t.hours, t.weight,
          round(urg, 2), t.difficulty, round(u, 3)) for t, u, urg in plan.utilities],
        columns=["Task", "Subject", "Due", "Hours", "Weight", "Urgency", "Difficulty", "U"]),
        hide_index=True, width="stretch")

    st.subheader("Step 2 · A* search: the order chosen and when each task is done")
    st.dataframe(pd.DataFrame(
        [(k, t.name, round(u_of[t.name], 3), when(plan.starts[t.name]), when(plan.finishes[t.name]), t.due,
          plan.late_hours[t.name], round(plan.costs[t.name], 2)) for k, t in enumerate(plan.order, 1)],
        columns=["Order", "Task", "U", "Starts", "Finishes", "Due", "Late hours", "Cost"]),
        hide_index=True, width="stretch")

    st.subheader("Step 3 · Hours per subject")
    st.dataframe(pd.DataFrame(
        [(s, r["total"], r["class"], r["goal"], r["tasks"], r["study"], r["extra"], r["planned"])
         for s, r in plan.budget.items()],
        columns=["Subject", "Weekly total", "Class", "Study goal", "Tasks/projects", "Study (topics)",
                 "Extra hours", "Study placed"]),
        hide_index=True, width="stretch")
