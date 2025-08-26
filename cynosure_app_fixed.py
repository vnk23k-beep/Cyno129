# -*- coding: utf-8 -*-
import json, re
from datetime import datetime, timedelta
from pathlib import Path
import pandas as pd
import streamlit as st

APP_TITLE = "Cynosure 2025 — Event Manager"

# -----------------------------
# Paths / constants
# -----------------------------
BASE_DIR = Path(__file__).parent
EVENTS_JSON = BASE_DIR / "cynosure_events.json"
STORE_JSON = BASE_DIR / "participants_store.json"
CONSOLIDATED_CSV = BASE_DIR / "CYNOSURE_PARTICIPANTS_CONSOLIDATED.csv"

# CSV header: match the wording from the participant list PDF
CSV_COLUMNS = [
    "NAME OF THE EVENT",
    "TEACHER IN CHARGE",
    "NAME OF PARTICIPANTS",
    "EMAIL ID OF PARTICIPANTS",
    "PHONE NUMBER",
    "STD",
    "DIV",
    "DATES",
    "CATEGORY"
]

# ----- Streamlit compatibility helpers -----
def safe_container(border=False):
    try:
        return st.container(border=border)
    except TypeError:
        return st.container()

def popover_ctx(label, key=None):
    # Streamlit >=1.32 has st.popover; older versions do not.
    if hasattr(st, "popover"):
        return st.popover(label, key=key)
    # Fallback to expander with same label
    return st.expander(label)

def safe_rerun():
    if hasattr(st, "rerun"):
        st.rerun()
    else:
        st.experimental_rerun()

# -----------------------------
# Utilities
# -----------------------------
def norm(s: str) -> str:
    if not s:
        return ""
    return re.sub(r"\s+", " ", str(s).strip().lower())

def ekey(s: str) -> str:
    return norm(s)

def today_str() -> str:
    return datetime.now().strftime("%a %d %b %Y, %I:%M %p")

def load_json(path: Path, fallback=None):
    try:
        if path.exists():
            return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        pass
    return fallback

def save_json(path: Path, data: dict):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")

# -----------------------------
# Data boot
# -----------------------------
if not EVENTS_JSON.exists():
    st.error("Missing cynosure_events.json next to this file. Make sure it's placed alongside the app.")
    st.stop()

EVENTS_RAW = load_json(EVENTS_JSON, {"events": []}).get("events", [])
EVENTS_BY_KEY = {ekey(ev.get("name","")): ev for ev in EVENTS_RAW}

DEFAULT_STORE = {
    "participants": [],   # rows: event_key, event, name_key, name, phone, email, grade(std), div, subcat
    "messages": [],       # rows: to, to_key, from, from_key, event, event_key, text, timestamp
    "event_meta": {},     # ev_name -> {"subcategories": [...]}
    "updated_at": ""
}

if not STORE_JSON.exists():
    save_json(STORE_JSON, DEFAULT_STORE)

def load_store():
    data = load_json(STORE_JSON, DEFAULT_STORE.copy())
    # sanitize
    for p in data.get("participants", []):
        p.setdefault("event", "")
        p.setdefault("event_key", ekey(p.get("event","")))
        p.setdefault("name", "")
        p.setdefault("name_key", norm(p.get("name","")))
        p.setdefault("phone", "")
        p.setdefault("email", "")
        p.setdefault("grade", "")
        p.setdefault("div", "")
        p.setdefault("subcat", "")
    data.setdefault("messages", [])
    data.setdefault("event_meta", {})
    return data

def save_store(data):
    data["updated_at"] = datetime.now().isoformat()
    save_json(STORE_JSON, data)

# -----------------------------
# Category extraction from brochure blocks
# -----------------------------
def extract_age_gender_subcats(brochure_block: str, age_category_field: str = ""):
    """
    Parse 'Age Category' lines like:
    Age Category: I. 6th to 8th  II. 9th to 12th
    or textual variants in the brochure block.
    Also detect 'Boys'/'Girls'/'Open' if present.
    Return list of clean subcategory labels suitable for UI.
    """
    subcats = []

    text = brochure_block or ""
    # Try a direct "Age Category" capture
    m = re.search(r'Age\s*Category\s*:\s*(.+)', text, flags=re.IGNORECASE)
    if m:
        tail = m.group(1)
        # Split on common separators or roman markers
        parts = re.split(r'(?:\bI{1,3}\.?|IV\.?)\s*[:\.\-]?', tail)
        # If the split yields few parts, fallback to splitting on commas or newlines
        if len(parts) <= 1:
            parts = re.split(r'[,\n]+', tail)
        for raw in parts:
            raw = raw.strip()
            if not raw:
                continue
            # Clean examples: "6th to 8th", "9th to 12th", "8th to 12th", etc.
            if re.search(r'\b\d+(?:st|nd|rd|th)\b', raw, flags=re.I):
                label = raw
                if not re.match(r'Category\s+', raw, flags=re.I):
                    # this is just the range; keep as-is
                    pass
                if label not in subcats:
                    subcats.append(label)

    # If still empty, try the age_category_field from JSON
    if not subcats and age_category_field:
        # Extract all grade ranges like "6th to 8th"
        ranges = re.findall(
            r'\b(\d+(?:st|nd|rd|th)\s*(?:to|-)\s*\d+(?:st|nd|rd|th))\b',
            age_category_field,
            flags=re.I
        )
        if ranges:
            for r in ranges:
                v = r.replace("-", " to ").strip()
                if v not in subcats:
                    subcats.append(v)
        else:
            # Single open range like "8th to 12th"
            if re.search(r'\b\d+(?:st|nd|rd|th)\s*(?:to|-)\s*\d+(?:st|nd|rd|th)\b', age_category_field, flags=re.I):
                v = re.sub(r'\s*-\s*', ' to ', age_category_field).strip()
                if v not in subcats:
                    subcats.append(v)

    # Gender detection
    if re.search(r'\b(boys|girls|male|female)\b', text, flags=re.I):
        genders = []
        if re.search(r'\bboys?\b', text, flags=re.I):
            genders.append("Boys")
        if re.search(r'\bgirls?\b', text, flags=re.I):
            genders.append("Girls")
        # combine gender with age buckets if present
        if subcats:
            gsub = []
            for sc in subcats:
                for g in genders:
                    gsub.append(f"{g} — {sc}")
            subcats = gsub
        else:
            subcats = genders

    # If nothing found at all, default to "Open"
    if not subcats:
        subcats = ["Open"]

    # Deduplicate while preserving order
    seen = set()
    clean = []
    for sc in subcats:
        if sc not in seen:
            clean.append(sc)
            seen.add(sc)
    return clean

# -----------------------------
# Event time parsing and timeline
# -----------------------------
def parse_event_times(ev: dict):
    """
    Attempt to parse start/end datetimes from 'date', 'time', 'date_info_duty', or brochure text.
    We assume festival dates are 2025-09-26 and 2025-09-27 based on the brochure.
    """
    day_map = {
        "friday": "2025-09-26",
        "saturday": "2025-09-27",
        "26": "2025-09-26",
        "27": "2025-09-27",
    }

    # Figure out day from fields
    day_source = " ".join([str(ev.get("date","")), str(ev.get("date_info_duty","")), str(ev.get("brochure_block",""))])
    day = None
    if re.search(r'\bfriday\b', day_source, flags=re.I) or re.search(r'\b26\b', day_source):
        day = "2025-09-26"
    if re.search(r'\bsaturday\b', day_source, flags=re.I) or re.search(r'\b27\b', day_source):
        day = "2025-09-27" if not re.search(r'\bboth\b', day_source, flags=re.I) else None

    # Special: BOTH days
    both = re.search(r'\bboth\b', day_source, flags=re.I) or re.search(r'26\s*and\s*27', day_source)
    if both:
        sdt = datetime(2025,9,26,9,0)
        edt = datetime(2025,9,27,17,0)
        return sdt, edt

    # Parse time window
    tsource = " ".join([str(ev.get("time","")), str(ev.get("brochure_block",""))])
    timere = re.compile(r'(\d{1,2})(?::(\d{2}))?\s*(a\.m\.|p\.m\.|am|pm|noon)?', flags=re.I)
    times = timere.findall(tsource)
    def to_24(h, m, ampm):
        m = int(m) if m else 0
        h = int(h)
        if ampm:
            a = ampm.lower().replace(".", "")
            if a == "noon":
                return 12, 0
            if a == "pm" and h != 12:
                h += 12
            if a == "am" and h == 12:
                h = 0
        return h, m

    sdt = edt = None
    if times:
        if len(times) >= 2:
            h1, m1, ap1 = times[0]
            h2, m2, ap2 = times[1]
            sh, sm = to_24(h1, m1, ap1)
            eh, em = to_24(h2, m2, ap2)
            base = datetime.strptime(day or "2025-09-26", "%Y-%m-%d")
            sdt = base.replace(hour=sh, minute=sm)
            edt = base.replace(hour=eh, minute=em)
        else:
            h1, m1, ap1 = times[0]
            sh, sm = to_24(h1, m1, ap1)
            base = datetime.strptime(day or "2025-09-26", "%Y-%m-%d")
            sdt = base.replace(hour=sh, minute=sm)
            edt = sdt + timedelta(hours=2)
    else:
        if day:
            base = datetime.strptime(day, "%Y-%m-%d")
            sdt = base.replace(hour=9, minute=0)
            edt = sdt + timedelta(hours=2)

    return sdt, edt

def status_badge(sdt, edt):
    now = datetime.now()
    if not sdt:
        return "⏱️ Time TBD"
    if now < sdt:
        delta = sdt - now
        days = delta.days
        hours = delta.seconds // 3600
        mins = (delta.seconds % 3600) // 60
        if days > 0:
            return f"🕒 Starts in {days}d {hours}h {mins}m"
        return f"🕒 Starts in {hours}h {mins}m"
    if edt and now > edt:
        return "✅ Completed"
    return "🔴 On-going"

# -----------------------------
# Store helpers
# -----------------------------
def upsert_participant(ev_name: str, name: str, phone: str, email: str, grade: str, div: str, subcat: str):
    s = load_store()
    evk = ekey(ev_name)
    nk = norm(name)
    sc = subcat.strip()
    found = False
    for row in s["participants"]:
        if row.get("event_key")==evk and row.get("name_key")==nk and (row.get("subcat") or "")==sc:
            row.update({
                "event": ev_name, "name": name, "phone": phone, "email": email,
                "grade": grade, "div": div, "subcat": sc
            })
            found = True
            break
    if not found:
        s["participants"].append({
            "event": ev_name,
            "event_key": evk,
            "name": name,
            "name_key": nk,
            "phone": phone,
            "email": email,
            "grade": grade,
            "div": div,
            "subcat": sc
        })
    save_store(s)

def remove_participant(ev_name: str, name: str, subcat: str):
    s = load_store()
    evk = ekey(ev_name)
    nk = norm(name)
    sc = subcat.strip()
    s["participants"] = [r for r in s["participants"]
                         if not (r.get("event_key")==evk and r.get("name_key")==nk and (r.get("subcat") or "")==sc)]
    save_store(s)

def participants_for_event(ev_name: str, subcat_filter: str = "All"):
    s = load_store()
    evk = ekey(ev_name)
    rows = [r for r in s["participants"] if r.get("event_key")==evk]
    if subcat_filter != "All":
        rows = [r for r in rows if (r.get("subcat") or "")==subcat_filter]
    rows.sort(key=lambda r: (r.get("subcat") or "", r.get("name","").lower()))
    return rows

def send_message(to: str, from_: str, ev_name: str, text: str):
    text = (text or "").strip()
    if not text:
        return
    s = load_store()
    s["messages"].append({
        "to": to, "to_key": norm(to),
        "from": from_, "from_key": norm(from_),
        "event": ev_name, "event_key": ekey(ev_name),
        "text": text,
        "timestamp": datetime.now().isoformat()
    })
    save_store(s)

def thread_for(ev_name: str, participant_name: str):
    s = load_store()
    evk = ekey(ev_name)
    pk = norm(participant_name)
    th = [m for m in s["messages"] if m.get("event_key")==evk and (m.get("to_key")==pk or m.get("from_key")==pk)]
    th.sort(key=lambda m: m["timestamp"])
    return th

# -----------------------------
# UI helpers
# -----------------------------
def ensure_event_meta(ev_name: str):
    s = load_store()
    s.setdefault("event_meta", {})
    if ev_name not in s["event_meta"]:
        s["event_meta"][ev_name] = {"subcategories": []}
        save_store(s)
    return load_store()["event_meta"][ev_name]

def set_event_subcategories(ev_name: str, subcats: list):
    s = load_store()
    s.setdefault("event_meta", {})
    s["event_meta"].setdefault(ev_name, {"subcategories": []})
    cleaned = []
    seen = set()
    for sc in subcats:
        sc = sc.strip()
        if sc and sc not in seen:
            cleaned.append(sc)
            seen.add(sc)
    s["event_meta"][ev_name]["subcategories"] = cleaned
    save_store(s)

def consolidate_to_csv():
    s = load_store()
    rows = []
    for p in s.get("participants", []):
        ev = EVENTS_BY_KEY.get(p.get("event_key"), {})
        date_field = ev.get("date") or ev.get("date_info_duty","")
        rows.append({
            "NAME OF THE EVENT": ev.get("name",""),
            "TEACHER IN CHARGE": ev.get("teacher_in_charge",""),
            "NAME OF PARTICIPANTS": p.get("name",""),
            "EMAIL ID OF PARTICIPANTS": p.get("email",""),
            "PHONE NUMBER": p.get("phone",""),
            "STD": p.get("grade",""),
            "DIV": p.get("div",""),
            "DATES": date_field,
            "CATEGORY": p.get("subcat","") or "Open"
        })
    df = pd.DataFrame(rows, columns=CSV_COLUMNS)
    df.to_csv(CONSOLIDATED_CSV, index=False, encoding="utf-8-sig")
    return CONSOLIDATED_CSV

def render_message_bubble(m, me_name: str):
    who = "🟦 You" if norm(m.get("from",""))==norm(me_name) else f"🟪 {m.get('from','')}"
    ts = datetime.fromisoformat(m["timestamp"]).strftime("%d %b, %I:%M %p")
    st.markdown(f"- **{who}** · _{ts}_  \n  {m.get('text','')}")

# -----------------------------
# Streamlit page
# -----------------------------
st.set_page_config(page_title=APP_TITLE, layout="wide")
st.title(APP_TITLE)
st.caption("Built for managing per-category forms, live messaging, and a brochure-accurate timeline.")
st.info(f"🕒 Now: {today_str()}")

# Simple identity bar
colA, colB, colC = st.columns([1.2,1,1])
with colA:
    role = st.radio("Role", ["Admin", "Participant"], horizontal=True, key="role_selector")
with colB:
    your_name = st.text_input("Your full name").strip()
with colC:
    if role == "Admin":
        admin_ok = st.text_input("Admin PIN", type="password", placeholder="Enter PIN").strip() == "vxxxk"
    else:
        admin_ok = False
    st.write("")

if role == "Admin" and not admin_ok:
    st.warning("Admin features are locked. Enter the correct PIN to enable.")
is_admin = (role == "Admin" and admin_ok)

# -----------------------------
# Tabs layout (original feel)
# -----------------------------
tab_timeline, tab_events, tab_export = st.tabs(["🗓️ Timeline", "📚 Events", "📤 Export / CSV"])

with tab_export:
    st.subheader("Export (Participants PDF format)")
    if st.button("💾 Export Consolidated CSV"):
        path = consolidate_to_csv()
        st.success(f"CSV written to: {path}")
        st.download_button("⬇️ Download CSV", data=open(path, "rb").read(),
                           file_name=Path(path).name, mime="text/csv")

with tab_timeline:
    st.subheader("Auto-ordered Timeline")
    timeline = []
    for ev in EVENTS_RAW:
        sdt, edt = parse_event_times(ev)
        timeline.append((sdt, edt, ev))
    timeline.sort(key=lambda t: (t[0] or datetime.max))

    for sdt, edt, ev in timeline:
        sdt_str = sdt.strftime("%a %d %b, %I:%M %p") if sdt else "TBD"
        edt_str = edt.strftime("%I:%M %p") if edt else ""
        st.markdown(f"**{ev.get('name','')}** — {sdt_str}" + (f" to {edt_str}" if edt_str else "") + f" · {status_badge(sdt, edt)}")

    # Compact table view
    tdf = pd.DataFrame([
        {
            "Event": ev.get("name",""),
            "Start": (sdt.strftime("%Y-%m-%d %H:%M") if sdt else "TBD"),
            "End": (edt.strftime("%Y-%m-%d %H:%M") if edt else "TBD"),
            "Venue": ev.get("venue",""),
            "Status": status_badge(sdt, edt)
        } for sdt, edt, ev in timeline
    ])
    st.dataframe(tdf, hide_index=True, use_container_width=True)

with tab_events:
    st.subheader("Events")

    # Optional search
    q = st.text_input("Search events (by name/teacher)").strip().lower()

    for ev in EVENTS_RAW:
        name = ev.get("name","")
        teacher = ev.get("teacher_in_charge","")
        if q and (q not in name.lower() and q not in teacher.lower()):
            continue

        ev_key = ekey(name)
        sdt, edt = parse_event_times(ev)

        with safe_container(border=True):
            st.markdown(f"### {name}")
            c1, c2, c3, c4 = st.columns([1.2,1.2,1,1])
            with c1:
                st.write(f"**Category:** {ev.get('category','')}")
                st.write(f"**Age (from brochure):** {ev.get('age_category','')}")
            with c2:
                if ev.get("date") or ev.get("date_info_duty"):
                    st.write(f"**Date:** {ev.get('date') or ev.get('date_info_duty','')}")
                if ev.get("time"):
                    st.write(f"**Time:** {ev.get('time')}")
                if ev.get("venue"):
                    st.write(f"**Venue:** {ev.get('venue')}")
            with c3:
                st.write(f"**Teacher:** {teacher}")
                st.write(status_badge(sdt, edt))
            with c4:
                # Sync categories from brochure (Admin)
                if is_admin:
                    if st.button("🔎 Auto-detect categories", key=f"autocat_{ev_key}"):
                        subcats = extract_age_gender_subcats(ev.get("brochure_block",""), ev.get("age_category",""))
                        set_event_subcategories(name, subcats)
                        st.success("Categories imported from brochure.")
                st.write("")

            # Brochure copy block for reference
            with st.expander("Brochure text (word-for-word)"):
                st.code(ev.get("brochure_block","(missing)"))

            st.divider()

            # --- Participants & per-category forms ---
            meta = ensure_event_meta(name)
            subcats = ["General"] + meta.get("subcategories", [])
            # Select active subcategory
            left, right = st.columns([1,1])
            with left:
                active_subcat = st.selectbox("Select category", options=subcats, key=f"active_subcat_{ev_key}")
            with right:
                if is_admin:
                    with popover_ctx("✏️ Manage categories"):
                        new_sc = st.text_input("Add category").strip()
                        if st.button("Add", key=f"add_{ev_key}") and new_sc and new_sc not in subcats:
                            cur = meta.get("subcategories", [])
                            cur.append(new_sc)
                            set_event_subcategories(name, cur)
                            safe_rerun()
                        # Remove existing
                        existing = meta.get("subcategories", [])
                        if existing:
                            rm = st.selectbox("Remove category", ["--"] + existing, key=f"rm_{ev_key}")
                            if rm != "--" and st.button("Remove", key=f"rm_btn_{ev_key}"):
                                cur = [x for x in existing if x != rm]
                                set_event_subcategories(name, cur)
                                safe_rerun()

            # --- Category-specific draft form state ---
            draft_key = f"draft::{ev_key}::{active_subcat}"
            if draft_key not in st.session_state:
                st.session_state[draft_key] = {"name":"", "phone":"", "email":"", "grade":"", "div":""}

            with st.expander("➕ Add / Update participant (draft persists per category)"):
                f1, f2 = st.columns([1.2,1])
                with f1:
                    nm = st.text_input("Full name", key=f"name_{draft_key}", value=st.session_state[draft_key]["name"])
                    ph = st.text_input("Phone number", key=f"phone_{draft_key}", value=st.session_state[draft_key]["phone"])
                    em = st.text_input("Email ID", key=f"email_{draft_key}", value=st.session_state[draft_key]["email"])
                    gr = st.text_input("STD (Grade)", key=f"grade_{draft_key}", value=st.session_state[draft_key]["grade"])
                    dv = st.text_input("DIV (Division)", key=f"div_{draft_key}", value=st.session_state[draft_key]["div"])
                with f2:
                    st.info("Draft is remembered for each category. Switch categories to see saved drafts.")
                    if st.button("💾 Save to list", key=f"save_{draft_key}"):
                        st.session_state[draft_key] = {"name": nm, "phone": ph, "email": em, "grade": gr, "div": dv}
                        if nm.strip():
                            upsert_participant(name, nm.strip(), ph.strip(), em.strip(), gr.strip(), dv.strip(),
                                               "" if active_subcat=="General" else active_subcat)
                            st.success("Saved.")
                        else:
                            st.warning("Please enter a name.")
                    if st.button("🧹 Clear draft", key=f"clear_{draft_key}"):
                        st.session_state[draft_key] = {"name":"", "phone":"", "email":"", "grade":"", "div":""}
                        safe_rerun()

            # --- Current participants table for this event/category ---
            flt = st.selectbox("Filter list", options=["All"] + subcats, key=f"flt_{ev_key}")
            rows = participants_for_event(name, flt)
            if rows:
                df = pd.DataFrame([{
                    "Name": r.get("name",""),
                    "Phone": r.get("phone",""),
                    "Email": r.get("email",""),
                    "STD": r.get("grade",""),
                    "DIV": r.get("div",""),
                    "Category": r.get("subcat","") or "General"
                } for r in rows])
                st.dataframe(df, hide_index=True, use_container_width=True)
            else:
                st.info("No participants yet for this selection.")

            # Remove a participant
            if is_admin and rows:
                with popover_ctx("🗑️ Remove a participant"):
                    cands = [f"{r.get('name','')} — {(r.get('subcat','') or 'General')}" for r in rows]
                    ch = st.selectbox("Choose", options=["--"] + cands, key=f"rm_sel_{ev_key}")
                    if ch != "--" and st.button("Remove selected", key=f"rm_go_{ev_key}"):
                        nm, sc = ch.split(" — ")
                        remove_participant(name, nm, sc if sc!="General" else "")
                        st.success("Removed.")
                        safe_rerun()

            st.divider()

            # --- Live messaging ---
            with st.expander("💬 Live messages"):
                leftm, rightm = st.columns([1.2,1])
                with leftm:
                    s = load_store()
                    ev_msgs = [m for m in s.get("messages", []) if m.get("event_key")==ev_key]
                    # Fix sort + slice bug
                    ev_msgs.sort(key=lambda m: m.get("timestamp",""))
                    ev_msgs = ev_msgs[-50:]  # last 50
                    if your_name:
                        if role == "Participant" and not is_admin:
                            ev_msgs = [m for m in ev_msgs if norm(m.get("to",""))==norm(your_name) or norm(m.get("from",""))==norm(your_name)]
                    for m in ev_msgs[-20:]:
                        render_message_bubble(m, your_name or "You")

                with rightm:
                    st.caption("Send a message for this event")
                    to_options = ["All"] + [r.get("name","") for r in participants_for_event(name, "All")]
                    to_sel = st.selectbox("To", options=to_options, key=f"msgto_{ev_key}")
                    msg_text = st.text_input("Message", key=f"msgtxt_{ev_key}")
                    if st.button("Send", key=f"send_{ev_key}"):
                        if not your_name.strip():
                            st.warning("Please enter your name at the top.")
                        else:
                            if to_sel == "All":
                                for r in participants_for_event(name, "All"):
                                    send_message(r.get("name",""), your_name, name, msg_text)
                                st.success("Sent to all current participants for this event.")
                            else:
                                send_message(to_sel, your_name, name, msg_text)
                                st.success(f"Sent to {to_sel}.")

st.success("Ready. Use the tabs to manage participants, sync categories, chat, and export the consolidated CSV.")
