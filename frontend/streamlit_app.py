# frontend/streamlit_app.py
"""
Polished Streamlit UI for Milestone 1

Features:
 - Top-right Register / Login toggle
 - Register -> auto-switch to Login with prefilled email
 - Login -> role-aware Dashboard (User / Admin)
 - User Dashboard:
     * Combined Create Project form (project_name + personas + either GitHub URL OR ZIP)
     * If ZIP chosen: creates project then uploads ZIP and shows immediate backend response
     * If GitHub URL chosen: create project with github_url (backend downloads archive)
     * Project list displayed as friendly cards (no raw JSON)
     * Upload ZIP to existing project via selectbox (prevents non-int project IDs)
 - Shows backend validation messages clearly
 - Uses st.rerun() if available, otherwise experimental_rerun()

How to run:
 1. Ensure backend running: uvicorn app.main:app --reload --port 8000
 2. Install frontend deps: pip install streamlit requests
 3. Run: streamlit run frontend/streamlit_app.py
"""

import os
import streamlit as st
import requests
from typing import List, Dict, Any

API_BASE = os.environ.get("API_BASE", "http://localhost:8000/api")


# --------------------------
# Helpers for API calls
# --------------------------
def headers() -> dict:
    token = st.session_state.get("token")
    return {"Authorization": f"Bearer {token}"} if token else {}


def safe_json(resp: requests.Response):
    try:
        return resp.json()
    except Exception:
        return {"_raw_text": resp.text}


def api_post(path: str, json=None, files=None, timeout=30) -> requests.Response:
    url = f"{API_BASE}{path}"
    try:
        if files:
            return requests.post(url, files=files, headers=headers(), timeout=timeout)
        return requests.post(url, json=json, headers=headers(), timeout=timeout)
    except Exception as e:
        # return a fake response-like object with status_code 0 and text error
        class Dummy:
            status_code = 0
            text = str(e)

            def json(self):
                return {"error": str(e)}
        return Dummy()


def api_get(path: str, timeout=20) -> requests.Response:
    url = f"{API_BASE}{path}"
    try:
        return requests.get(url, headers=headers(), timeout=timeout)
    except Exception as e:
        class Dummy:
            status_code = 0
            text = str(e)

            def json(self):
                return {"error": str(e)}
        return Dummy()


# --------------------------
# Session state defaults
# --------------------------
if "token" not in st.session_state:
    st.session_state["token"] = None
if "view" not in st.session_state:
    st.session_state["view"] = "auth"  # or "dashboard"
if "auth_mode" not in st.session_state:
    st.session_state["auth_mode"] = "login"  # "login" or "register"
if "prefill_email" not in st.session_state:
    st.session_state["prefill_email"] = ""
if "user_info" not in st.session_state:
    st.session_state["user_info"] = None
if "projects_cache" not in st.session_state:
    st.session_state["projects_cache"] = []
if "last_fetch_at" not in st.session_state:
    st.session_state["last_fetch_at"] = 0
if "c_zip_counter" not in st.session_state:
    st.session_state["c_zip_counter"] = 0
if "upload_zip_counter" not in st.session_state:
    st.session_state["upload_zip_counter"] = 0



# --------------------------
# Utility: safe rerun (compat with streamlit versions)
# --------------------------
def safe_rerun():
    try:
        if hasattr(st, "rerun"):
            st.rerun()
        else:
            st.experimental_rerun()
    except Exception:
        # If rerun fails in this environment, do nothing — UI will reflect state on next interaction
        pass


# --------------------------
# Top bar with Register/Login toggle
# --------------------------
def top_bar():
    """Top navigation bar — shows Register/Login when logged out,
    and Logout when logged in."""
    c1, c2, c3 = st.columns([4, 1, 1])
    c1.markdown("### MultiAgent DocSys — Milestone 1")

    # --- If user is logged in, show Logout button only ---
    if st.session_state.get("token"):
        user = st.session_state.get("user_info", {})
        role = user.get("role", "user").capitalize()
        email = user.get("email", "unknown")
        #c3.markdown(f"**{role}**<br><small>{email}</small>", unsafe_allow_html=True)
        if c2.button("Logout", key="top_logout"):
            # clear session state values
            for key in ["token", "user_info", "view", "auth_mode", "projects_cache"]:
                if key in st.session_state:
                    del st.session_state[key]
            st.session_state["view"] = "auth"
            st.session_state["auth_mode"] = "login"
            st.success("Logged out successfully.")
            safe_rerun()
    else:
        # --- If not logged in, show Register/Login ---
        if c3.button("Register", key="top_register"):
            st.session_state["auth_mode"] = "register"
            st.session_state["view"] = "auth"
            safe_rerun()
        if c2.button("Login", key="top_login"):
            st.session_state["auth_mode"] = "login"
            st.session_state["view"] = "auth"
            safe_rerun()

# --------------------------
# Authentication UI
# --------------------------
def auth_ui():
    st.subheader("Authentication")
    st.write("Use the top-right buttons to switch between Register and Login.")

    if st.session_state["auth_mode"] == "register":
        with st.form("register_form", clear_on_submit=False):
            r_email = st.text_input("Email", key="r_email")
            r_name = st.text_input("Full name (optional)", key="r_name")
            r_password = st.text_input("Password", type="password", key="r_password")
            r_role = st.selectbox("Role", ["user", "admin"], key="r_role")
            submitted = st.form_submit_button("Register")
            if submitted:
                if not r_email or not r_password:
                    st.error("Email and password are required.")
                else:
                    resp = api_post("/auth/register", json={
                        "email": r_email,
                        "password": r_password,
                        "full_name": r_name or None,
                        "role": r_role
                    })
                    if resp.status_code in (200, 201):
                        st.success("Registered successfully. Please login.")
                        st.session_state["auth_mode"] = "login"
                        st.session_state["prefill_email"] = r_email
                        safe_rerun()
                    else:
                        # show server details
                        j = safe_json(resp)
                        st.error(f"Registration failed: {resp.status_code} — {j}")

    else:
        # login form
        with st.form("login_form", clear_on_submit=False):
            default_email = st.session_state.get("prefill_email", "")
            l_email = st.text_input("Email", key="l_email", value=default_email)
            l_password = st.text_input("Password", type="password", key="l_password")
            submitted = st.form_submit_button("Login")
            if submitted:
                if not l_email or not l_password:
                    st.error("Email and password are required.")
                else:
                    resp = api_post("/auth/token", json={"email": l_email, "password": l_password})
                    if resp.status_code == 200:
                        token = safe_json(resp).get("access_token")
                        if not token:
                            st.error("Login response missing access token.")
                        else:
                            st.session_state["token"] = token
                            # try to fetch user info
                            me = api_get("/auth/me")
                            if me.status_code == 200:
                                st.session_state["user_info"] = safe_json(me)
                            else:
                                # fallback minimal info if /auth/me not implemented
                                st.session_state["user_info"] = {"email": l_email, "role": "user"}
                            st.success("Login successful — redirecting to dashboard...")
                            st.session_state["view"] = "dashboard"
                            safe_rerun()
                    else:
                        j = safe_json(resp)
                        st.error(f"Login failed: {resp.status_code} — {j}")


# --------------------------
# Project helpers
# --------------------------
def fetch_my_projects(force: bool = False) -> List[Dict[str, Any]]:
    # simple caching
    import time
    now = int(time.time())
    if not force and st.session_state["projects_cache"] and (now - st.session_state["last_fetch_at"] < 5):
        return st.session_state["projects_cache"]
    resp = api_get("/projects/mine")
    if resp.status_code == 200:
        st.session_state["projects_cache"] = safe_json(resp)
        st.session_state["last_fetch_at"] = now
        return st.session_state["projects_cache"]
    else:
        st.session_state["projects_cache"] = []
        return []


# --------------------------
# Combined Create Project flow (one-step)
# --------------------------
def create_project_combined():
    st.subheader("Create Project (one-step)")

    # Use dynamic key for file uploader so we can clear it by incrementing counter
    zip_widget_key = f"c_zip_{st.session_state.get('c_zip_counter', 0)}"

    with st.form("create_combined", clear_on_submit=False):
        pname = st.text_input("Project name", value="", key="c_name")
        persona_sde = st.checkbox("Include SDE persona", value=True, key="c_sde")
        persona_pm = st.checkbox("Include PM persona", value=True, key="c_pm")

        st.markdown("**Provide either a public GitHub URL OR upload a ZIP file.** (At least one required)")
        github_url = st.text_input("Public GitHub URL (optional)", key="c_github")
        uploaded_file = st.file_uploader("ZIP file (optional)", type=["zip"], key=zip_widget_key)

        submit = st.form_submit_button("Create Project")

    if not submit:
        return

    # client-side validation rules
    if not pname:
        st.error("Project name is required.")
        return
    if not (persona_sde or persona_pm):
        st.error("Select at least one persona (SDE or PM).")
        return
    if not github_url and not uploaded_file:
        st.error("Provide either a GitHub URL or upload a ZIP file.")
        return
    if uploaded_file and not uploaded_file.name.lower().endswith(".zip"):
        st.error("Uploaded file must be a .zip archive.")
        return

    # If user supplied only GitHub URL -> create project with github_url
    if github_url and not uploaded_file:
        payload = {
            "project_name": pname,
            "persona_sde": bool(persona_sde),
            "persona_pm": bool(persona_pm),
            "github_url": github_url
        }
        resp = api_post("/projects/create", json=payload, timeout=60)
        if resp.status_code in (200, 201, 202):
            data = safe_json(resp)
            pid = data.get("project_id")
            st.success("Analysis Started")
            if pid:
                st.info(f"Project ID: {pid}")
            # clear form fields: reset text and prefill keys
            st.session_state["c_name"] = ""
            st.session_state["c_github"] = ""
            st.session_state["c_sde"] = True
            st.session_state["c_pm"] = True
            # refresh project list
            fetch_my_projects(force=True)
        else:
            j = safe_json(resp)
            st.error(f"Create failed: {resp.status_code} — {j}")
        return

    # If uploaded_file provided -> create project first (no github_url), then upload file
    payload = {
        "project_name": pname,
        "persona_sde": bool(persona_sde),
        "persona_pm": bool(persona_pm),
        "github_url": None
    }
    create_resp = api_post("/projects/create", json=payload, timeout=30)
    if create_resp.status_code not in (200, 201, 202):
        j = safe_json(create_resp)
        st.error(f"Create project failed: {create_resp.status_code} — {j}")
        return

    pid = safe_json(create_resp).get("project_id")
    if not pid:
        st.error("Server did not return project_id. Please check server logs.")
        return

    # upload the zip to the new project (the backend's upload endpoint performs validation)
    files = {"file": (uploaded_file.name, uploaded_file.getvalue(), "application/zip")}
    up_resp = api_post(f"/projects/{pid}/upload", files=files, timeout=120)
    if up_resp.status_code in (200, 202):
        st.success("Analysis Started (ZIP uploaded)")
        st.info(f"Project ID: {pid}")
        # Clear form fields (including uploader) by resetting session state
        st.session_state["c_name"] = ""
        st.session_state["c_github"] = ""
        st.session_state["c_sde"] = True
        st.session_state["c_pm"] = True
        # increment uploader counter to reset file_uploader widget
        st.session_state["c_zip_counter"] = st.session_state.get("c_zip_counter", 0) + 1
        # refresh projects
        fetch_my_projects(force=True)
    else:
        j = safe_json(up_resp)
        st.error(f"Upload failed: {up_resp.status_code} — {j}")
        fetch_my_projects(force=True)

# --------------------------
# Upload ZIP to existing project (selectbox to ensure numeric id)
# --------------------------
def upload_zip_to_existing():
    st.subheader("Upload ZIP to existing project")
    projects = fetch_my_projects()
    if not projects:
        st.info("No projects found — create a project first.")
        return
    options = [f"{p['id']} — {p['project_name']} (status: {p['status']})" for p in projects]
    selected = st.selectbox("Select project", options, key="upload_select")
    sel_id = int(selected.split(" — ")[0])

    # dynamic uploader key so we can reset it by incrementing counter
    upload_key = f"upload_existing_zip_{st.session_state.get('upload_zip_counter', 0)}"
    uploaded = st.file_uploader("ZIP file (required)", type=["zip"], key=upload_key)

    if st.button("Upload to selected project"):
        if not uploaded:
            st.error("Please choose a .zip file.")
            return
        files = {"file": (uploaded.name, uploaded.getvalue(), "application/zip")}
        resp = api_post(f"/projects/{sel_id}/upload", files=files, timeout=120)
        if resp.status_code in (200, 202):
            st.success("Analysis Started (upload accepted).")
            # increment counter to clear uploader
            st.session_state["upload_zip_counter"] = st.session_state.get("upload_zip_counter", 0) + 1
            fetch_my_projects(force=True)
        else:
            j = safe_json(resp)
            st.error(f"Upload failed: {resp.status_code} — {j}")
            fetch_my_projects(force=True)

# --------------------------
# Friendly Projects List
# --------------------------
def projects_list_ui():
    st.subheader("My Projects")
    projects = fetch_my_projects()
    if not projects:
        st.info("You have no projects yet.")
        return

    for p in projects:
        with st.container():
            cols = st.columns([3, 1, 1])
            cols[0].markdown(f"**{p['project_name']}**  \nID: `{p['id']}`  \nStatus: **{p['status']}**")
            cols[1].markdown(f"SDE: {'✅' if p.get('persona_sde') else '—'}")
            cols[2].markdown(f"PM: {'✅' if p.get('persona_pm') else '—'}")
            with st.expander("Details & Actions", expanded=False):
                st.write("Created at:", p.get("created_at"))
                st.write("Updated at:", p.get("updated_at"))
                actions = st.columns(3)
                if actions[0].button("Refresh status", key=f"refresh_{p['id']}"):
                    s = api_get(f"/projects/{p['id']}/status")
                    if s.status_code == 200:
                        st.json(safe_json(s))
                        fetch_my_projects(force=True)
                    else:
                        st.error(f"Failed to fetch status: {s.status_code} — {safe_json(s)}")
                if actions[1].button("Pause", key=f"pause_{p['id']}"):
                    r = api_post(f"/projects/{p['id']}/pause")
                    if r.status_code in (200, 201, 202):
                        st.success("Paused")
                    else:
                        st.error(f"Pause failed: {r.status_code} — {safe_json(r)}")
                    fetch_my_projects(force=True)
                if actions[2].button("Resume", key=f"resume_{p['id']}"):
                    r = api_post(f"/projects/{p['id']}/resume")
                    if r.status_code in (200, 201, 202):
                        st.success("Resumed")
                    else:
                        st.error(f"Resume failed: {r.status_code} — {safe_json(r)}")
                    fetch_my_projects(force=True)
                st.markdown("---")
                st.write("Raw status endpoint (debug):")
                st.code(api_get(f"/projects/{p['id']}/status").text)


# --------------------------
# Dashboard pages
# --------------------------
def user_dashboard():
    st.header(f"User Dashboard — {st.session_state['user_info'].get('email', '')}")
    create_project_combined()
    st.markdown("---")
    upload_zip_to_existing()
    st.markdown("---")
    projects_list_ui()


def admin_dashboard():
    st.header("Admin Dashboard (placeholder)")
    st.info("Admin features will be added in later milestones.")


# --------------------------
# Main app
# --------------------------
def main():
    st.set_page_config(page_title="MultiAgent DocSys - Milestone 1", layout="wide")
    top_bar()

    # Auth view
    if st.session_state["view"] == "auth" or not st.session_state.get("token"):
        auth_ui()
        st.markdown("---")
        st.caption("After login you'll be taken to the Dashboard.")
        return

    # Dashboard view (ensure we have user_info)
    if not st.session_state.get("user_info"):
        me = api_get("/auth/me")
        if me.status_code == 200:
            st.session_state["user_info"] = safe_json(me)
        else:
            # fallback minimal info
            st.session_state["user_info"] = {"email": "unknown", "role": "user"}

    role = st.session_state["user_info"].get("role", "user")
    if str(role).lower() == "admin":
        st.sidebar.success("Admin")
        admin_dashboard()
    else:
        st.sidebar.success("User")
        user_dashboard()

    st.markdown("---")
    if st.button("Open Swagger docs (backend)"):
        st.write("Open in browser: http://localhost:8000/docs")


if __name__ == "__main__":
    main()
