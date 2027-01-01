import streamlit as st
from google import genai
from supabase import create_client, Client
import plotly.graph_objects as go
from datetime import date, timedelta
import json

st.set_page_config(page_title="FitForm", page_icon="💪", layout="centered")

@st.cache_resource
def init_clients():
    supabase: Client = create_client(
        st.secrets["SUPABASE_URL"],
        st.secrets["SUPABASE_KEY"]
    )
    ai_client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    return supabase, ai_client

supabase, ai_client = init_clients()

# --- Database Helpers ---
def get_profile():
    res = supabase.table("user_profile").select("*").limit(1).execute()
    return res.data[0] if res.data else {}

def get_recent_workouts(days=15):
    cutoff = (date.today() - timedelta(days=days)).isoformat()
    res = (
        supabase.table("workout_logs")
        .select("*")
        .gte("log_date", cutoff)
        .order("log_date", desc=True)
        .execute()
    )
    return res.data if res.data else []

def get_todays_nutrition():
    today_str = date.today().isoformat()
    res = supabase.table("nutrition_logs").select("*").eq("log_date", today_str).execute()
    return res.data if res.data else []

def get_checkins(limit=30):
    res = supabase.table("daily_checkins").select("*").order("log_date", desc=False).limit(limit).execute()
    return res.data if res.data else []

def estimate_macros_with_gemini(meal_desc: str, portion: str) -> dict:
    prompt = f"""
Estimate the nutritional values for the following meal.
Meal: {meal_desc}
Portion: {portion}

Return ONLY a valid JSON object with these exact keys (no markdown fences, no extra text):
{{
  "calories": integer,
  "protein_g": number,
  "carbs_g": number,
  "fats_g": number,
  "key_minerals": "short comma-separated string of top 2-3 minerals"
}}
"""
    resp = ai_client.models.generate_content(
        model="gemini-3.5-flash-lite",
        contents=prompt
    )
    raw = resp.text.strip().removeprefix("```json").removeprefix("```").removesuffix("```").strip()
    return json.loads(raw)

# --- UI ---
st.title("💪 FitForm")
profile = get_profile()

tab_plan, tab_log, tab_report, tab_profile = st.tabs([
    "Today's Plan", "Log & EOD", "15-Day Report", "Profile"
])

# ---------------------------------------------------------
# TAB 1: TODAY'S PLAN (Workout + 1 Daily Skill Drill + Meals)
# ---------------------------------------------------------
with tab_plan:
    st.subheader("Generate Today's Routine & Meals")
    skill_goal = profile.get("target_skills") or "Full Push-up & Core Stability"
    st.caption(f"🎯 **Active Skill Goal:** {skill_goal}")

    with st.form("plan_form"):
        focus_area = st.text_input(
            "Workout focus today (leave blank for auto-suggestion)",
            placeholder="e.g., shoulders, core, legs, mobility"
        )
        cuisine_pref = st.text_input(
            "Cuisine craving today",
            placeholder="e.g., South Indian, Mexican, Asian, home food"
        )
        prep_time = st.slider("Time available for meal prep (mins)", 10, 90, 30, step=5)
        available_ingredients = st.text_input(
            "Key ingredients on hand (optional)",
            placeholder="e.g., paneer, oats, spinach, eggs, curd, dal"
        )
        generate_btn = st.form_submit_button("✨ Generate My Day", use_container_width=True)

    if generate_btn:
        with st.spinner("Building your adaptive plan..."):
            recent_workouts = get_recent_workouts(15)
            todays_meals = get_todays_nutrition()

            prompt = f"""
You are a personalized strength, body recomposition, and nutrition coach for Avani.
Profile:
- Height: {profile.get('height_cm')} cm | Weight: {profile.get('weight_kg')} kg
- Current: Waist {profile.get('waist_cm')} cm, Lower Stomach {profile.get('lower_stomach_cm')} cm, Hips {profile.get('hips_cm')} cm
- Targets: Weight {profile.get('target_weight_kg')} kg, Waist {profile.get('target_waist_cm')} cm, Lower Stomach {profile.get('target_lower_stomach_cm')} cm, Hips {profile.get('target_hips_cm')} cm
- Equipment: {profile.get('equipment')}
- Diet Preferences: {profile.get('diet_preferences')}
- Active Skill Goal: {skill_goal}

Last 15 days of workout logs:
{json.dumps(recent_workouts[:10], default=str)}

Meals already logged today:
{json.dumps(todays_meals, default=str)}

Today's Inputs:
- Focus Area: {focus_area if focus_area else 'Auto-suggest based on recent workout logs'}
- Cuisine Craving: {cuisine_pref if cuisine_pref else 'Suggest based on preferences'}
- Max Prep Time: {prep_time} mins
- Ingredients: {available_ingredients if available_ingredients else 'Standard vegetarian pantry + optional chicken/fish'}

Please output a clean, mobile-friendly plan with:
1. **Today's Checklist** (3–4 short habits/tasks).
2. **Main Workout Routine** (warm-up + sets/reps/rest using available equipment, progressing slightly from recent logs).
3. **🎯 Daily Skill Drill (1 Exercise)** specifically designed to move her closer to **{skill_goal}**, with a clear cue on form and how to know when she's ready to level up.
4. **Meal Plan & Timing** (Breakfast, Lunch, Dinner, Snack respecting prep time, cuisine craving, and avoiding seafood/red meat), showing estimated protein, carbs, fats, calories, and key minerals.
"""
            try:
                response = ai_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt
                )
                plan_text = response.text
                st.session_state["last_plan"] = plan_text

                supabase.table("workout_logs").insert({
                    "log_date": date.today().isoformat(),
                    "focus_area": focus_area or "Auto-suggested",
                    "routine_json": {"generated_plan": plan_text}
                }).execute()
                st.success("Plan generated & saved to your 15-day history!")
            except Exception as e:
                st.error(f"Error generating plan: {e}")

    if "last_plan" in st.session_state:
        st.markdown(st.session_state["last_plan"])

# ---------------------------------------------------------
# TAB 2: LOG & EOD (Auto-Calorie Meal Logger + EOD Check-in)
# ---------------------------------------------------------
with tab_log:
    st.subheader("1. Log a Meal (Auto-Calculates Calories)")
    st.caption("Just enter what you ate and the portion — Gemini calculates calories, macros & minerals.")
    with st.form("meal_form"):
        meal_slot = st.selectbox("Meal Slot", ["Breakfast", "Lunch", "Dinner", "Snack"])
        meal_desc = st.text_input("Meal", placeholder="e.g., Paneer bhurji with multigrain roti")
        portion = st.text_input("Proportion / Quantity", placeholder="e.g., 1 katori bhurji + 2 medium rotis")
        calc_btn = st.form_submit_button("Calculate & Save Meal", use_container_width=True)

        if calc_btn:
            if not meal_desc or not portion:
                st.warning("Please enter both the meal and portion.")
            else:
                with st.spinner("Calculating calories & macros..."):
                    try:
                        est = estimate_macros_with_gemini(meal_desc, portion)
                        supabase.table("nutrition_logs").insert({
                            "log_date": date.today().isoformat(),
                            "meal_slot": meal_slot,
                            "meal_description": f"{meal_desc} ({portion})",
                            "calories": int(est["calories"]),
                            "protein_g": float(est["protein_g"]),
                            "carbs_g": float(est["carbs_g"]),
                            "fats_g": float(est["fats_g"]),
                            "key_minerals": est.get("key_minerals", "")
                        }).execute()
                        st.success(
                            f"Saved {meal_slot}! ~{est['calories']} kcal | "
                            f"P: {est['protein_g']}g | C: {est['carbs_g']}g | F: {est['fats_g']}g"
                        )
                    except Exception as e:
                        st.error(f"Could not calculate macros: {e}")

    st.divider()
    st.subheader("2. End-of-Day Workout & Skill Check-in")
    with st.form("workout_feedback_form"):
        status = st.radio(
            "Did you complete today's workout?",
            ["Completed", "Partially Completed", "Skipped / Rest Day"],
            horizontal=True
        )
        completed = st.text_area("What you completed (including today's skill drill)", placeholder="e.g., 3x12 goblet squats (3kg), 3x8 incline push-ups")
        unachieved = st.text_area("What was still hard or not achieved?", placeholder="e.g., couldn't hold full plank for 60s")
        energy = st.select_slider("Energy level today", options=["Low", "Moderate", "Good", "High"], value="Good")
        save_workout = st.form_submit_button("Save End-of-Day Output", use_container_width=True)
        if save_workout:
            supabase.table("workout_logs").insert({
                "log_date": date.today().isoformat(),
                "focus_area": f"EOD Status: {status}",
                "completed_items": completed,
                "unachieved_items": unachieved,
                "energy_level": energy
            }).execute()
            st.success(f"EOD check-in saved ({status})! Added to your 15-day analytics.")

    st.divider()
    st.subheader("3. Body Measurements & Symptoms")
    with st.form("checkin_form"):
        c1, c2 = st.columns(2)
        with c1:
            w = st.number_input("Weight (kg)", 30.0, 120.0, float(profile.get("weight_kg") or 58.0), step=0.1)
            waist = st.number_input("Waist (cm)", 40.0, 150.0, float(profile.get("waist_cm") or 73.0), step=0.5)
        with c2:
            lower_stomach = st.number_input("Lower Stomach (cm)", 40.0, 150.0, float(profile.get("lower_stomach_cm") or 83.0), step=0.5)
            hips = st.number_input("Hips (cm)", 50.0, 160.0, float(profile.get("hips_cm") or 96.0), step=0.5)
        symptoms = st.text_input("Bloating, digestion, or allergy notes", placeholder="e.g., mild bloating after dairy")
        if st.form_submit_button("Save Measurements", use_container_width=True):
            supabase.table("daily_checkins").insert({
                "log_date": date.today().isoformat(),
                "weight_kg": w,
                "waist_cm": waist,
                "lower_stomach_cm": lower_stomach,
                "hips_cm": hips,
                "bloating_or_symptoms": symptoms
            }).execute()
            st.success("Measurements saved!")

# ---------------------------------------------------------
# TAB 3: 15-DAY REPORT & ANALYTICS
# ---------------------------------------------------------
with tab_report:
    st.subheader("Today's Macro Totals")
    todays_meals = get_todays_nutrition()
    if todays_meals:
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Calories", f"{sum(m.get('calories') or 0 for m in todays_meals)}")
        m2.metric("Protein", f"{sum(float(m.get('protein_g') or 0) for m in todays_meals):.0f}g")
        m3.metric("Carbs", f"{sum(float(m.get('carbs_g') or 0) for m in todays_meals):.0f}g")
        m4.metric("Fats", f"{sum(float(m.get('fats_g') or 0) for m in todays_meals):.0f}g")
    else:
        st.info("No meals logged today yet.")

    st.divider()
    st.subheader("15-Day Workout Completion & Report")
    logs_15d = get_recent_workouts(15)
    eod_logs = [l for l in logs_15d if (l.get("focus_area") or "").startswith("EOD Status:")]

    completed_cnt = sum(1 for l in eod_logs if "Completed" in l["focus_area"] and "Partially" not in l["focus_area"])
    partial_cnt = sum(1 for l in eod_logs if "Partially" in l["focus_area"])
    skipped_cnt = sum(1 for l in eod_logs if "Skipped" in l["focus_area"])

    c1, c2, c3 = st.columns(3)
    c1.metric("Completed", completed_cnt)
    c2.metric("Partial", partial_cnt)
    c3.metric("Skipped / Rest", skipped_cnt)

    if st.button("📊 Generate My 15-Day Coach Report", use_container_width=True):
        if not logs_15d:
            st.warning("Log at least 1 workout in the last 15 days to generate a report.")
        else:
            with st.spinner("Analyzing your last 15 days..."):
                report_prompt = f"""
Analyze Avani's last 15 days of workout logs and write an encouraging, specific coaching report.
Active Skill Goal: {profile.get('target_skills') or 'General strength & toning'}
Summary Counts: Completed={completed_cnt}, Partial={partial_cnt}, Skipped/Rest={skipped_cnt}
Logs:
{json.dumps(eod_logs, default=str)}

Include:
1. **Consistency Score & Highlights** (what she did well).
2. **Patterns / Unachieved Items** (what kept feeling hard or got skipped).
3. **Next 7-Day Adjustments** (2–3 concrete tweaks to hit her skill goal and completion rate).
"""
                rep = ai_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=report_prompt
                )
                st.markdown(rep.text)

    if eod_logs:
        with st.expander("View last 15 days of check-ins"):
            for l in eod_logs:
                st.markdown(f"**{l['log_date']}** — {l['focus_area'].replace('EOD Status: ', '')} *(Energy: {l.get('energy_level') or 'N/A'})*")
                if l.get("completed_items"):
                    st.caption(f"✅ {l['completed_items']}")
                if l.get("unachieved_items"):
                    st.caption(f"⏳ {l['unachieved_items']}")

    st.divider()
    st.subheader("Measurement Trends")
    checkins = get_checkins()
    if checkins:
        dates = [c["log_date"] for c in checkins]
        fig = go.Figure()
        fig.add_trace(go.Scatter(x=dates, y=[c.get("waist_cm") for c in checkins], mode="lines+markers", name="Waist (cm)"))
        fig.add_trace(go.Scatter(x=dates, y=[c.get("lower_stomach_cm") for c in checkins], mode="lines+markers", name="Lower Stomach (cm)"))
        fig.add_trace(go.Scatter(x=dates, y=[c.get("hips_cm") for c in checkins], mode="lines+markers", name="Hips (cm)"))
        fig.update_layout(height=300, margin=dict(l=10, r=10, t=20, b=10), legend=dict(orientation="h"))
        st.plotly_chart(fig, use_container_width=True)
    else:
        st.info("Save your first measurement check-in in **Log & EOD** to see your chart.")

# ---------------------------------------------------------
# TAB 4: PROFILE & SKILL GOALS
# ---------------------------------------------------------
with tab_profile:
    st.subheader("Update Your Goals & Skill Targets")
    with st.form("profile_form"):
        t_weight = st.number_input("Target Weight (kg)", 30.0, 120.0, float(profile.get("target_weight_kg") or 55.0), step=0.5)
        t_waist = st.number_input("Target Waist (cm)", 40.0, 150.0, float(profile.get("target_waist_cm") or 68.0), step=0.5)
        t_stomach = st.number_input("Target Lower Stomach (cm)", 40.0, 150.0, float(profile.get("target_lower_stomach_cm") or 76.0), step=0.5)
        t_hips = st.number_input("Target Hips (cm)", 50.0, 160.0, float(profile.get("target_hips_cm") or 92.0), step=0.5)
        skills = st.text_input(
            "Target Fitness Skill Goal (1 daily drill will be generated for this)",
            value=profile.get("target_skills") or "Full Push-up & 2-min Plank"
        )
        workout_time = st.text_input("Preferred Workout Time", value=profile.get("preferred_workout_time") or "Morning")
        equipment = st.text_input("Equipment", value=profile.get("equipment") or "Bodyweight, 3 kg dumbbells")
        diet_pref = st.text_area("Diet Preferences", value=profile.get("diet_preferences") or "")

        if st.form_submit_button("Update Profile", use_container_width=True):
            supabase.table("user_profile").update({
                "target_weight_kg": t_weight,
                "target_waist_cm": t_waist,
                "target_lower_stomach_cm": t_stomach,
                "target_hips_cm": t_hips,
                "target_skills": skills,
                "preferred_workout_time": workout_time,
                "equipment": equipment,
                "diet_preferences": diet_pref
            }).eq("id", profile["id"]).execute()
            st.success("Profile & skill goal updated!")
