import streamlit as st
from google import genai
from supabase import create_client, Client
import plotly.graph_objects as go
from datetime import date
import json

# Page config for clean mobile viewing
st.set_page_config(page_title="FitForm", page_icon="💪", layout="centered")

# Initialize clients from Streamlit Secrets
@st.cache_resource
def init_clients():
    supabase: Client = create_client(
        st.secrets["SUPABASE_URL"],
        st.secrets["SUPABASE_KEY"]
    )
    ai_client = genai.Client(api_key=st.secrets["GEMINI_API_KEY"])
    return supabase, ai_client

supabase, ai_client = init_clients()

# Helper: Fetch profile & recent logs
def get_profile():
    res = supabase.table("user_profile").select("*").limit(1).execute()
    return res.data[0] if res.data else {}

def get_recent_workouts(limit=5):
    res = supabase.table("workout_logs").select("*").order("log_date", desc=True).limit(limit).execute()
    return res.data if res.data else []

def get_todays_nutrition():
    today_str = date.today().isoformat()
    res = supabase.table("nutrition_logs").select("*").eq("log_date", today_str).execute()
    return res.data if res.data else []

def get_checkins(limit=30):
    res = supabase.table("daily_checkins").select("*").order("log_date", desc=False).limit(limit).execute()
    return res.data if res.data else []

# UI Header
st.title("💪 FitForm")
profile = get_profile()

tab_plan, tab_log, tab_progress, tab_profile = st.tabs([
    "Today's Plan", "Log & Feedback", "Progress", "Profile"
])

# ---------------------------------------------------------
# TAB 1: TODAY'S PLAN (AI Generation)
# ---------------------------------------------------------
with tab_plan:
    st.subheader("Generate Today's Routine & Meals")
    
    with st.form("plan_form"):
        focus_area = st.text_input(
            "Workout focus today (leave blank for auto-suggestion)",
            placeholder="e.g., shoulders, core, legs, mobility"
        )
        cuisine_pref = st.text_input(
            "Cuisine craving today",
            placeholder="e.g., South Indian, Mexican, Asian, simple home food"
        )
        prep_time = st.slider("Time available for meal prep (mins)", 10, 90, 30, step=5)
        available_ingredients = st.text_input(
            "Key ingredients on hand (optional)",
            placeholder="e.g., paneer, oats, spinach, eggs, curd, dal"
        )
        generate_btn = st.form_submit_button("✨ Generate My Day", use_container_width=True)

    if generate_btn:
        with st.spinner("Building your adaptive plan..."):
            recent_workouts = get_recent_workouts(5)
            todays_meals = get_todays_nutrition()

            prompt = f"""
You are a personalized strength, body recomposition, and nutrition coach for Avani.
Here is her current profile:
- Height: {profile.get('height_cm')} cm | Weight: {profile.get('weight_kg')} kg
- Current Measurements: Waist {profile.get('waist_cm')} cm, Lower Stomach {profile.get('lower_stomach_cm')} cm, Hips {profile.get('hips_cm')} cm
- Targets: Weight {profile.get('target_weight_kg')} kg, Waist {profile.get('target_waist_cm')} cm, Lower Stomach {profile.get('target_lower_stomach_cm')} cm, Hips {profile.get('target_hips_cm')} cm
- Equipment: {profile.get('equipment')}
- Diet Preferences: {profile.get('diet_preferences')}
- Target Skills: {profile.get('target_skills') or 'General strength & toning'}
- Preferred Workout Time: {profile.get('preferred_workout_time') or 'Flexible'}

Recent Workout Logs (for progressive overload & avoiding repetition):
{json.dumps(recent_workouts, default=str)}

Meals already logged today:
{json.dumps(todays_meals, default=str)}

Today's Inputs:
- Requested Focus Area: {focus_area if focus_area else 'Auto-suggest based on recent workout logs'}
- Cuisine Craving: {cuisine_pref if cuisine_pref else 'Suggest based on preferences'}
- Max Prep Time per meal: {prep_time} mins
- Ingredients Available: {available_ingredients if available_ingredients else 'Standard vegetarian pantry + optional chicken/fish'}

Please provide a clear, mobile-friendly plan with:
1. **Today's Checklist** (3–5 short actionable habits/tasks).
2. **Progressive Workout Routine** (warm-up, main exercises with sets/reps/rest using available equipment, slightly progressing from last logs, plus 1 skill drill).
3. **Meal Plan & Timing** (Breakfast, Lunch, Dinner, and Snack options respecting prep time, cuisine craving, and avoiding seafood/red meat). Include approximate **protein, carbs, fats, calories, and key minerals** per meal so she hits her daily goals without exceeding them.
"""
            try:
                response = ai_client.models.generate_content(
                    model="gemini-3.5-flash-lite",
                    contents=prompt
                )
                plan_text = response.text
                st.session_state["last_plan"] = plan_text

                # Save workout focus & plan snippet to DB
                supabase.table("workout_logs").insert({
                    "log_date": date.today().isoformat(),
                    "focus_area": focus_area or "Auto-suggested",
                    "routine_json": {"generated_plan": plan_text}
                }).execute()

                st.success("Plan generated & saved!")
            except Exception as e:
                st.error(f"Error generating plan: {e}")

    if "last_plan" in st.session_state:
        st.markdown(st.session_state["last_plan"])

# ---------------------------------------------------------
# TAB 2: LOG & FEEDBACK
# ---------------------------------------------------------
with tab_log:
    st.subheader("1. Workout Feedback")
    with st.form("workout_feedback_form"):
        completed = st.text_area("What were you able to complete?", placeholder="e.g., 3x12 goblet squats (3kg), 2x10 push-ups")
        unachieved = st.text_area("What was still hard or not achieved?", placeholder="e.g., last 2 reps of plank shoulder taps felt shaky")
        energy = st.select_slider("Energy level today", options=["Low", "Moderate", "Good", "High"], value="Good")
        save_workout = st.form_submit_button("Save Workout Feedback", use_container_width=True)
        if save_workout:
            supabase.table("workout_logs").insert({
                "log_date": date.today().isoformat(),
                "completed_items": completed,
                "unachieved_items": unachieved,
                "energy_level": energy
            }).execute()
            st.success("Workout feedback saved!")

    st.divider()
    st.subheader("2. Log a Meal")
    with st.form("meal_form"):
        meal_slot = st.selectbox("Meal Slot", ["Breakfast", "Lunch", "Dinner", "Snack"])
        meal_desc = st.text_input("What did you eat?", placeholder="e.g., Paneer bhurji + 2 multigrain rotis")
        c1, c2 = st.columns(2)
        with c1:
            calories = st.number_input("Calories (kcal)", 0, 2000, 350, step=10)
            protein = st.number_input("Protein (g)", 0.0, 150.0, 20.0, step=1.0)
        with c2:
            carbs = st.number_input("Carbs (g)", 0.0, 250.0, 35.0, step=1.0)
            fats = st.number_input("Fats (g)", 0.0, 100.0, 12.0, step=1.0)
        minerals = st.text_input("Key minerals / notes", placeholder="e.g., Calcium, Iron, Magnesium")
        save_meal = st.form_submit_button("Log Meal", use_container_width=True)
        if save_meal:
            supabase.table("nutrition_logs").insert({
                "log_date": date.today().isoformat(),
                "meal_slot": meal_slot,
                "meal_description": meal_desc,
                "calories": int(calories),
                "protein_g": float(protein),
                "carbs_g": float(carbs),
                "fats_g": float(fats),
                "key_minerals": minerals
            }).execute()
            st.success(f"{meal_slot} logged!")

    st.divider()
    st.subheader("3. Daily Check-in & Measurements")
    with st.form("checkin_form"):
        c1, c2 = st.columns(2)
        with c1:
            w = st.number_input("Weight (kg)", 30.0, 120.0, float(profile.get("weight_kg") or 58.0), step=0.1)
            waist = st.number_input("Waist (cm)", 40.0, 150.0, float(profile.get("waist_cm") or 73.0), step=0.5)
        with c2:
            lower_stomach = st.number_input("Lower Stomach (cm)", 40.0, 150.0, float(profile.get("lower_stomach_cm") or 83.0), step=0.5)
            hips = st.number_input("Hips (cm)", 50.0, 160.0, float(profile.get("hips_cm") or 96.0), step=0.5)
        symptoms = st.text_input("Bloating, digestion, or allergy notes", placeholder="e.g., mild bloating after dairy")
        save_checkin = st.form_submit_button("Save Check-in", use_container_width=True)
        if save_checkin:
            supabase.table("daily_checkins").insert({
                "log_date": date.today().isoformat(),
                "weight_kg": w,
                "waist_cm": waist,
                "lower_stomach_cm": lower_stomach,
                "hips_cm": hips,
                "bloating_or_symptoms": symptoms
            }).execute()
            st.success("Check-in saved!")

# ---------------------------------------------------------
# TAB 3: PROGRESS
# ---------------------------------------------------------
with tab_progress:
    st.subheader("Today's Macro Totals")
    todays_meals = get_todays_nutrition()
    if todays_meals:
        tot_cal = sum(m.get("calories") or 0 for m in todays_meals)
        tot_p = sum(float(m.get("protein_g") or 0) for m in todays_meals)
        tot_c = sum(float(m.get("carbs_g") or 0) for m in todays_meals)
        tot_f = sum(float(m.get("fats_g") or 0) for m in todays_meals)

        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Calories", f"{tot_cal}")
        m2.metric("Protein", f"{tot_p:.0f}g")
        m3.metric("Carbs", f"{tot_c:.0f}g")
        m4.metric("Fats", f"{tot_f:.0f}g")
    else:
        st.info("No meals logged today yet. Head to **Log & Feedback** to add one!")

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
        st.info("Save your first check-in to start seeing your measurement trend chart.")

# ---------------------------------------------------------
# TAB 4: PROFILE & TARGETS
# ---------------------------------------------------------
with tab_profile:
    st.subheader("Update Your Goals & Baseline")
    with st.form("profile_form"):
        t_weight = st.number_input("Target Weight (kg)", 30.0, 120.0, float(profile.get("target_weight_kg") or 55.0), step=0.5)
        t_waist = st.number_input("Target Waist (cm)", 40.0, 150.0, float(profile.get("target_waist_cm") or 68.0), step=0.5)
        t_stomach = st.number_input("Target Lower Stomach (cm)", 40.0, 150.0, float(profile.get("target_lower_stomach_cm") or 76.0), step=0.5)
        t_hips = st.number_input("Target Hips (cm)", 50.0, 160.0, float(profile.get("target_hips_cm") or 92.0), step=0.5)
        skills = st.text_input("Target Fitness Skills", value=profile.get("target_skills") or "")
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
            st.success("Profile updated!")
