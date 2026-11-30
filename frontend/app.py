import os
from time import sleep

import streamlit as st
import extra_streamlit_components as stx
from datetime import date, datetime, time
from zoneinfo import ZoneInfo
from services.api_client import get, post, put
from components.chat import render_chat
from components.notifications import show_error, show_success, show_warning

st.set_page_config(page_title="Dental Clinic AI", page_icon="🦷", layout="wide")

# Browser cookie persistence keeps the authenticated user on the same role dashboard
# after refresh. The API validates the signed token and account status on restoration.
cookie_manager = stx.CookieManager(key="dental_clinic_cookie_manager")
SESSION_COOKIE = "dental_clinic_session"

def persist_login(token: str):
    from datetime import timedelta, timezone
    cookie_manager.set(
        SESSION_COOKIE, token,
        expires_at=datetime.now(timezone.utc) + timedelta(hours=24),
        same_site="lax",
        secure=os.getenv("COOKIE_SECURE", "false").strip().lower() == "true",
    )
    # The cookie is written by a browser component. If a rerun happens immediately,
    # that message is discarded and the cookie is never stored.
    sleep(0.3)

def clear_persisted_login():
    try:
        cookie_manager.delete(SESSION_COOKIE)
    except Exception:
        pass
    # Always give the browser component time to apply the deletion before a rerun.
    sleep(0.3)



# Restore the authenticated user after browser refresh/reconnect.
# CookieManager is a custom component: on the first script run after a refresh its
# browser-side cookie value has not reached Python yet. Retry briefly instead of
# showing the public login/register screen after a single missed read.
COOKIE_RESTORE_ATTEMPTS = 5

if ("auth_token" not in st.session_state or "user" not in st.session_state) and not st.session_state.get("_cookie_restore_attempted"):
    saved_token = cookie_manager.get(SESSION_COOKIE)
    if saved_token:
        st.session_state.auth_token = saved_token
        try:
            st.session_state.user = get("/auth/me")
            for key in ["_cookie_restore_attempted", "_cookie_restore_attempts", "_cookie_restore_error"]:
                st.session_state.pop(key, None)
        except Exception as exc:
            st.session_state.pop("auth_token", None)
            st.session_state.pop("user", None)
            message = str(exc)
            if message.startswith("Cannot connect to backend") or "timed out" in message.lower():
                # A transient backend outage must not destroy an otherwise valid login.
                st.session_state["_cookie_restore_error"] = f"Could not verify your session: {message}"
            else:
                clear_persisted_login()
                st.session_state["_cookie_restore_error"] = "Your session has expired or is no longer valid. Please log in again."
            st.session_state["_cookie_restore_attempted"] = True
            st.rerun()
    else:
        # Partial/incomplete session state should never be treated as authenticated.
        st.session_state.pop("auth_token", None)
        st.session_state.pop("user", None)
        attempts = st.session_state.get("_cookie_restore_attempts", 0) + 1
        st.session_state["_cookie_restore_attempts"] = attempts
        if attempts <= COOKIE_RESTORE_ATTEMPTS:
            st.caption("Restoring your session…")
            sleep(0.2)
            st.rerun()
        # Only give up after the browser component has had several chances to report.
        st.session_state["_cookie_restore_attempted"] = True

# A fresh installation opens on this public welcome screen. No seed patient is required.
def auth_screen():
    st.title("🦷 Dental Clinic AI")
    st.subheader("Your clinic, powered by a role-aware AI assistant")
    st.info("Welcome! If you are new, register as a patient or doctor before using the assistant. You can also use the manual login and registration forms below.")
    if st.session_state.get("_cookie_restore_error"):
        show_warning(st.session_state["_cookie_restore_error"])
        if st.button("Retry session restore", key="retry_session_restore"):
            for key in ["_cookie_restore_attempted", "_cookie_restore_attempts", "_cookie_restore_error"]:
                st.session_state.pop(key, None)
            st.rerun()
    left,right=st.columns([1.15,1])
    with left:
        st.markdown("### 💬 Ask the AI assistant")
        if "welcome_history" not in st.session_state: st.session_state.welcome_history=[]
        for item in st.session_state.welcome_history:
            with st.chat_message(item["role"]): st.markdown(item["content"])
        prompt=st.chat_input("For example: I want to register...")
        if prompt:
            st.session_state.welcome_history.append({"role":"user","content":prompt})
            with st.chat_message("user"): st.markdown(prompt)
            with st.chat_message("assistant"):
                with st.spinner("Thinking..."):
                    try:
                        result=post("/auth/assistant",{"message":prompt,"history":st.session_state.welcome_history[:-1]})
                        answer=result["reply"]
                        if result.get("action") == "open_registration" and result.get("role") in {"patient", "doctor"}:
                            st.session_state["registration_role"] = result["role"]
                            st.session_state["registration_requested"] = True
                        elif result.get("action") == "login":
                            st.session_state.auth_token = result["token"]
                            st.session_state.user = result["user"]
                            st.session_state.welcome_history = []
                            st.rerun()
                    except Exception as exc:
                        answer=(f"I couldn't reach the onboarding service ({exc}). You can still register using the secure Register form on the right. "
                                "Choose patient or doctor there; never send your password in chat.")
                    st.markdown(answer)
            st.session_state.welcome_history.append({"role":"assistant","content":answer})
    with right:
        if st.session_state.get("registration_requested"):
            st.session_state["account_view"] = "Register"
            st.session_state["registration_role_select"] = st.session_state.get("registration_role", "patient")
        account_view = st.radio(
            "Account", ["Login", "Register"], horizontal=True,
            index=1 if st.session_state.get("registration_requested") else 0,
            label_visibility="collapsed", key="account_view"
        )
        if account_view == "Login":
            st.markdown("### Welcome back")
            st.caption("You can also say **login me** in the AI chat to find your account, then enter your password here.")
            with st.form("login_form"):
                email=st.text_input("Email",key="login_email")
                password=st.text_input("Password",type="password",key="login_password")
                submitted=st.form_submit_button("Login",use_container_width=True)
            if submitted:
                try:
                    result=post("/auth/login",{"email":email,"password":password})
                    st.session_state.auth_token=result["token"]; st.session_state.user=result["user"]; persist_login(result["token"])
                    for key in ["_cookie_restore_attempted", "_cookie_restore_attempts", "_cookie_restore_error"]:
                        st.session_state.pop(key, None)
                    st.rerun()
                except Exception as exc: show_error(str(exc))
        else:
            st.markdown("### Create your account")
            if st.session_state.get("registration_requested"):
                st.success(f"The AI selected the {st.session_state.get('registration_role', 'patient')} registration path. Complete this secure form to create your account.")
            default_role = st.session_state.get("registration_role", "patient")
            # Keep role selection outside the form so Streamlit reruns immediately
            # and displays the doctor specialization field as soon as Doctor is selected.
            role = st.radio(
                "Register as",
                ["patient", "doctor"],
                index=0 if default_role == "patient" else 1,
                format_func=lambda value: value.title(),
                horizontal=True,
                key="registration_role_select",
            )
            with st.form("register_form"):
                name=st.text_input("Full name")
                email=st.text_input("Email address",key="reg_email")
                password=st.text_input("Password (minimum 8 characters)",type="password",key="reg_password")
                phone=st.text_input("Phone number",help="Required for patient accounts") if role=="patient" else None
                specialization=st.selectbox("Specialization",["General Dentist","Orthodontist","Endodontist","Periodontist","Prosthodontist","Pediatric Dentist","Oral Surgeon"]) if role=="doctor" else None
                notes=st.text_area("Medical notes / relevant history (optional)") if role=="patient" else None
                submitted=st.form_submit_button("Create account",use_container_width=True)
            if submitted:
                payload={"role":role,"full_name":name,"email":email,"password":password,"phone":phone,"specialization":specialization,"notes":notes}
                try:
                    result=post("/auth/register",payload)
                    if result.get("pending_approval"):
                        show_warning(result.get("message", "Your dentist registration is awaiting administrator approval."))
                    else:
                        st.session_state.auth_token=result["token"]; st.session_state.user=result["user"]; persist_login(result["token"])
                        for key in ["_cookie_restore_attempted", "_cookie_restore_attempts", "_cookie_restore_error", "registration_requested", "registration_role"]:
                            st.session_state.pop(key, None)
                        show_success("Account created successfully. You are now logged in."); st.rerun()
                except Exception as exc: show_error(str(exc))

if "auth_token" not in st.session_state or "user" not in st.session_state:
    auth_screen(); st.stop()

user=st.session_state.user
role=user["role"]
with st.sidebar:
    st.title("🦷 Dental Clinic AI")
    st.write(f"**{user['full_name']}**")
    st.caption(role.title()+" account")
    if st.button("Log out",use_container_width=True):
        clear_persisted_login()
        for key in ["auth_token","user","chat_messages","active_chat_key","current_thread_id","_cookie_restore_attempted","_cookie_restore_attempts","_cookie_restore_error"]: st.session_state.pop(key,None)
        st.session_state["_cookie_restore_attempted"] = True
        st.rerun()

st.title("Dental Clinic Operations Agent")
st.caption("AI assistant and role-based clinic workspace")
if role=="patient":
    tab_chat,tab_appointments=st.tabs(["💬 AI Assistant","📅 My Appointments"])
    with tab_chat:
        st.subheader(f"Patient assistant — {user['full_name']}")
        st.caption("Manage only your own profile, reports and appointments. Upload dental reports here and ask the assistant to find the best matching dentist.")
        render_chat(user)
    with tab_appointments:
        try:
            rows=get("/appointments",params={"patient_id":user["patient_id"]})
            if rows: st.dataframe(rows,use_container_width=True,hide_index=True)
            else: st.info("You have no appointments yet. Ask the AI assistant to find available slots and book one.")
        except Exception as exc: show_error(str(exc))
elif role == "admin":
    tab_dashboard,tab_dentists,tab_patients,tab_appointments,tab_reports,tab_activity,tab_chat,tab_settings = st.tabs(["🏥 Dashboard", "👩‍⚕️ Dentists", "🧑‍🤝‍🧑 Patients", "📅 Appointments", "📄 Reports", "🧾 Audit Logs", "💬 Admin AI", "⚙️ Settings"])
    with tab_dashboard:
        st.subheader("Clinic overview")
        try:
            overview = get("/admin/overview")
            cols = st.columns(5)
            for col, label, key in zip(cols, ["Patients", "Active dentists", "Pending approvals", "Appointments", "Booked"], ["patients", "dentists", "pending_dentists", "appointments", "booked_appointments"]):
                col.metric(label, overview.get(key, 0))
        except Exception as exc: show_error(str(exc))
        st.info("Use the tabs to manage dentists, monitor appointments, inspect audit logs and ask the Admin AI assistant.")
    with tab_dentists:
        st.subheader("Dentist management")
        try:
            dentists = get("/admin/dentists")
            if dentists:
                st.dataframe(dentists, use_container_width=True, hide_index=True)
                st.markdown("#### Account access")
                for dentist in dentists:
                    status_label = "Active" if dentist["active"] else "Inactive"
                    c_info, c_action = st.columns([3, 1])
                    c_info.write(f"**{dentist['full_name']}** — {dentist['specialization']} · {status_label}")
                    action = "deactivate" if dentist["active"] else "activate"
                    disabled = dentist["approval_status"] != "approved" and action == "activate"
                    if c_action.button(action.title(), key=f"dentist_status_{dentist['id']}", disabled=disabled):
                        st.session_state["pending_account_change"] = {"kind": "dentist", "id": dentist["id"], "name": dentist["full_name"], "action": action}
                        st.rerun()
            pending = [d for d in dentists if d["approval_status"] == "pending"]
            for dentist in pending:
                with st.container(border=True):
                    st.write(f"**{dentist['full_name']}** — {dentist['specialization']} (#{dentist['id']})")
                    c1, c2 = st.columns(2)
                    if c1.button("Approve", key=f"approve_{dentist['id']}"):
                        post(f"/admin/dentists/{dentist['id']}/approve", {}); show_success("Dentist approved."); st.rerun()
                    if c2.button("Reject", key=f"reject_{dentist['id']}"):
                        post(f"/admin/dentists/{dentist['id']}/reject", {"reason":"Rejected by clinic administrator"}); show_success("Dentist registration rejected."); st.rerun()
        except Exception as exc: show_error(str(exc))
        st.markdown("#### Create dentist account")
        with st.form("admin_create_dentist"):
            dname=st.text_input("Dentist full name"); demail=st.text_input("Dentist email"); dpassword=st.text_input("Temporary password (min 8 characters)", type="password"); dspec=st.selectbox("Specialization", ["General Dentist","Orthodontist","Endodontist","Periodontist","Prosthodontist","Pediatric Dentist","Oral Surgeon"]); create=st.form_submit_button("Create approved dentist")
        if create:
            try: post("/admin/dentists", {"full_name":dname,"email":demail,"password":dpassword,"specialization":dspec}); show_success("Dentist account created."); st.rerun()
            except Exception as exc: show_error(str(exc))
        pending_change = st.session_state.get("pending_account_change")
        if pending_change and pending_change.get("kind") == "dentist":
            st.warning(f"Confirm {pending_change['action']} for {pending_change['name']}? Existing appointments and historical records will be preserved.")
            reason = st.text_input("Reason (optional)", key=f"dentist_change_reason_{pending_change['id']}")
            confirm_col, cancel_col = st.columns(2)
            if confirm_col.button("Confirm", key=f"confirm_dentist_change_{pending_change['id']}"):
                try:
                    post(f"/admin/dentists/{pending_change['id']}/{pending_change['action']}", {"reason": reason})
                    st.session_state.pop("pending_account_change", None)
                    show_success(f"Dentist account {pending_change['action']}d.")
                    st.rerun()
                except Exception as exc: show_error(str(exc))
            if cancel_col.button("Cancel", key=f"cancel_dentist_change_{pending_change['id']}"):
                st.session_state.pop("pending_account_change", None)
                st.rerun()
    with tab_patients:
        st.subheader("Patient directory")
        try:
            rows=get("/admin/patients")
            if rows:
                st.dataframe(rows, use_container_width=True, hide_index=True)
                st.markdown("#### Account access")
                for patient in rows:
                    status_label = "Active" if patient["active"] else "Inactive"
                    c_info, c_action = st.columns([3, 1])
                    c_info.write(f"**{patient['full_name']}** — {patient.get('email') or patient.get('phone')} · {status_label}")
                    action = "deactivate" if patient["active"] else "activate"
                    if c_action.button(action.title(), key=f"patient_status_{patient['id']}"):
                        st.session_state["pending_account_change"] = {"kind": "patient", "id": patient["id"], "name": patient["full_name"], "action": action}
                        st.rerun()
            else:
                st.info("No patients registered yet.")
        except Exception as exc: show_error(str(exc))
        pending_change = st.session_state.get("pending_account_change")
        if pending_change and pending_change.get("kind") == "patient":
            st.warning(f"Confirm {pending_change['action']} for {pending_change['name']}? Existing appointments and historical records will be preserved.")
            reason = st.text_input("Reason (optional)", key=f"patient_change_reason_{pending_change['id']}")
            confirm_col, cancel_col = st.columns(2)
            if confirm_col.button("Confirm", key=f"confirm_patient_change_{pending_change['id']}"):
                try:
                    post(f"/admin/patients/{pending_change['id']}/{pending_change['action']}", {"reason": reason})
                    st.session_state.pop("pending_account_change", None)
                    show_success(f"Patient account {pending_change['action']}d.")
                    st.rerun()
                except Exception as exc: show_error(str(exc))
            if cancel_col.button("Cancel", key=f"cancel_patient_change_{pending_change['id']}"):
                st.session_state.pop("pending_account_change", None)
                st.rerun()
    with tab_reports:
        st.subheader("Uploaded dental report index")
        st.caption("This view lists report metadata only. Open report contents only when required and authorized.")
        try:
            rows=get("/admin/reports")
            if rows: st.dataframe(rows, use_container_width=True, hide_index=True)
            else: st.info("No uploaded reports.")
        except Exception as exc: show_error(str(exc))
    with tab_appointments:
        st.subheader("Clinic appointments")
        try:
            rows=get("/admin/appointments")
            if rows: st.dataframe(rows, use_container_width=True, hide_index=True)
            else: st.info("No appointments found.")
        except Exception as exc: show_error(str(exc))
    with tab_activity:
        st.subheader("Clinic audit log")
        try:
            rows=get("/admin/activity", params={"limit":200})
            if rows: st.dataframe(rows, use_container_width=True, hide_index=True)
            else: st.info("No activity recorded yet.")
        except Exception as exc: show_error(str(exc))
    with tab_chat:
        st.subheader("Clinic Operations AI")
        st.caption("Admin-only agent: clinic analytics, dentist approvals and clinic activity. It cannot use patient or doctor agent tools.")
        render_chat(user)
    with tab_settings:
        st.subheader("AI memory diagnostics")
        if st.button("Check semantic and episodic memory"):
            try: st.json(get("/admin/memory/health"))
            except Exception as exc: show_error(str(exc))
        st.divider()
        st.subheader("Update the single Admin account")
        with st.form("admin_credentials_update"):
            current=st.text_input("Current password", type="password")
            new_email=st.text_input("New email (optional)")
            new_name=st.text_input("New display name (optional)")
            new_password=st.text_input("New password (12+ characters, optional)", type="password")
            save=st.form_submit_button("Update Admin credentials")
        if save:
            try:
                payload={"current_password":current}
                if new_email: payload["new_email"]=new_email
                if new_name: payload["new_full_name"]=new_name
                if new_password: payload["new_password"]=new_password
                put("/admin/credentials", data=payload); clear_persisted_login(); show_success("Admin account updated. Log in again with the updated credentials.")
                for key in ["auth_token", "user", "_cookie_restore_attempts", "_cookie_restore_error"]:
                    st.session_state.pop(key, None)
                st.session_state["_cookie_restore_attempted"] = True
                st.rerun()
            except Exception as exc: show_error(str(exc))
else:
    tab_dashboard,tab_chat,tab_schedule,tab_directory=st.tabs(["🏥 Doctor Dashboard","💬 AI Assistant","🗓️ My Availability","👩‍⚕️ Doctors Directory"])
    with tab_dashboard:
        st.subheader(f"Doctor workspace — {user['full_name']}")
        try:
            rows=get(f"/dentists/{user['dentist_id']}/appointments")
            upcoming=[r for r in rows if r["status"]=="booked"]
            c1,c2=st.columns(2); c1.metric("Booked appointments",len(upcoming)); c2.metric("Patients seen / booked",len({r['patient_id'] for r in rows}))
            st.markdown("#### Appointments and booked time slots")
            if rows: st.dataframe(rows,use_container_width=True,hide_index=True)
            else: st.info("No appointments are currently linked to your account.")
        except Exception as exc: show_error(str(exc))
        st.caption("Select an appointment's patient in the AI chat and ask for their recorded history. The agent checks that the patient has an appointment with your account before showing any history.")
    with tab_chat:
        st.subheader("Doctor AI assistant")
        st.caption("Ask about your appointments, booked slots, weekly schedule, or an authorized patient's recorded history.")
        render_chat(user)
    with tab_schedule:
        st.subheader("Manage your weekly availability")
        st.markdown("#### Your saved weekly schedule")
        try:
            saved_schedule=get(f"/dentists/{user['dentist_id']}/schedule")
            if saved_schedule:
                st.dataframe(saved_schedule,use_container_width=True,hide_index=True)
            else:
                st.info("No weekly availability has been configured yet.")
        except Exception as exc:
            show_error(str(exc))
        st.markdown("#### Add or update a day")
        with st.form("doctor_schedule_form"):
            weekday=st.selectbox("Day",[(0,"Monday"),(1,"Tuesday"),(2,"Wednesday"),(3,"Thursday"),(4,"Friday"),(5,"Saturday"),(6,"Sunday")],format_func=lambda x:x[1])
            start=st.time_input("Start time",value=time(9,0)); end=st.time_input("End time",value=time(17,0)); duration=st.selectbox("Slot duration (minutes)",[15,20,30,45,60],index=2)
            submitted=st.form_submit_button("Save availability")
        if submitted:
            try:
                result=put(f"/dentists/{user['dentist_id']}/schedule",params={"weekday":weekday[0],"start_time":start.strftime("%H:%M"),"end_time":end.strftime("%H:%M"),"slot_minutes":duration},data={})
                show_success("Your weekly availability was saved.")
                st.rerun()
            except Exception as exc: show_error(str(exc))


    with tab_directory:
        st.subheader("Available clinic doctors")
        st.caption("This directory shows active doctors and their configured weekly schedules. It does not guarantee a live free appointment slot.")
        try:
            directory=get("/dentists/directory/available",)
            if not directory:
                st.info("No active doctors are listed.")
            for doctor in directory:
                with st.expander(f"{doctor['full_name']} — {doctor['specialization']}"):
                    if doctor["weekly_schedule"]:
                        st.dataframe(doctor["weekly_schedule"],use_container_width=True,hide_index=True)
                    else:
                        st.caption("No weekly schedule configured.")
        except Exception as exc:
            show_error(str(exc))
