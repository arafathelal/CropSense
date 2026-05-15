"""
Crop Prediction Web Application
================================
Flask backend for serving crop predictions using a pre-trained
StackingClassifier model. All encoders and scalers are loaded from
saved .joblib files — nothing is re-trained at runtime.
"""

import os
import traceback

import joblib
import numpy as np
import pandas as pd
from flask import Flask, jsonify, render_template, request

# ---------------------------------------------------------------------------
# App Configuration
# ---------------------------------------------------------------------------
app = Flask(__name__)
app.config["SECRET_KEY"] = os.environ.get("SECRET_KEY", "crop-prediction-secret-key")

# ---------------------------------------------------------------------------
# Paths – resolve relative to *this* file so it works from any CWD
# ---------------------------------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
MODEL_PATH = os.path.join(BASE_DIR, "crop_prediction_model.joblib")
FEATURE_ENC_PATH = os.path.join(BASE_DIR, "feature_encoders.joblib")
LABEL_ENC_PATH = os.path.join(BASE_DIR, "label_encoder.joblib")
SCALER_PATH = os.path.join(BASE_DIR, "scaler.joblib")

# ---------------------------------------------------------------------------
# Load saved artefacts (once, at startup)
# ---------------------------------------------------------------------------
print("[INFO] Loading model and preprocessing artefacts …")

model = joblib.load(MODEL_PATH)
feature_encoders = joblib.load(FEATURE_ENC_PATH)  # dict[str, LabelEncoder]
label_encoder = joblib.load(LABEL_ENC_PATH)        # LabelEncoder for target

# Scaler is optional – load only if the file exists
scaler = None
if os.path.exists(SCALER_PATH):
    scaler = joblib.load(SCALER_PATH)
    print("[INFO] Scaler loaded successfully.")
else:
    print("[INFO] No scaler.joblib found – skipping scaling step.")

print("[INFO] All artefacts loaded successfully.")

# ---------------------------------------------------------------------------
# Feature metadata (EXACT order must match training)
# ---------------------------------------------------------------------------
FEATURE_ORDER = [
    "District",
    "Season",
    "Avg Temp",
    "Avg Humidity",
    "Transplant",
    "Growth",
    "Harvest",
    "Max Temp",
    "Min Temp",
    "Max Relative Humidity",
    "Min Relative Humidity",
]

CATEGORICAL_COLUMNS = ["District", "Season", "Transplant", "Growth", "Harvest"]

NUMERICAL_COLUMNS = [
    "Avg Temp",
    "Avg Humidity",
    "Max Temp",
    "Min Temp",
    "Max Relative Humidity",
    "Min Relative Humidity",
]

# ---------------------------------------------------------------------------
# Helper: build the dropdown options from saved encoders
# ---------------------------------------------------------------------------
def get_dropdown_options() -> dict:
    """Return a dict mapping each categorical column to its list of
    human-readable class labels (sorted alphabetically)."""
    options = {}
    for col in CATEGORICAL_COLUMNS:
        encoder = feature_encoders[col]
        options[col] = sorted(encoder.classes_.tolist())
    return options


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@app.route("/")
def index():
    """Render the main prediction form."""
    options = get_dropdown_options()
    return render_template("index.html", options=options)


@app.route("/api/options", methods=["GET"])
def api_options():
    """Return dropdown options as JSON (for dynamic JS use)."""
    return jsonify(get_dropdown_options())


@app.route("/predict", methods=["POST"])
def predict():
    """
    Accept form data (JSON), preprocess exactly as training, predict,
    decode, and return the crop name.
    """
    try:
        data = request.get_json(force=True)

        # --- 1. Validate all required fields are present ----------------
        missing = [f for f in FEATURE_ORDER if f not in data or data[f] == ""]
        if missing:
            return jsonify({
                "success": False,
                "error": f"Missing required field(s): {', '.join(missing)}"
            }), 400

        # --- 2. Encode categorical values using saved encoders ----------
        encoded_values = {}
        for col in CATEGORICAL_COLUMNS:
            raw_value = str(data[col]).strip()
            encoder = feature_encoders[col]
            # Ensure the value is known to the encoder
            if raw_value not in encoder.classes_:
                return jsonify({
                    "success": False,
                    "error": (
                        f"Unknown value '{raw_value}' for '{col}'. "
                        f"Valid options: {encoder.classes_.tolist()}"
                    )
                }), 400
            encoded_values[col] = encoder.transform([raw_value])[0]

        # --- 3. Parse numerical values ----------------------------------
        numerical_values = {}
        for col in NUMERICAL_COLUMNS:
            try:
                numerical_values[col] = float(data[col])
            except (ValueError, TypeError):
                return jsonify({
                    "success": False,
                    "error": f"Invalid numeric value for '{col}': {data[col]}"
                }), 400

        # --- 4. Build DataFrame in EXACT feature order ------------------
        row = {}
        for col in FEATURE_ORDER:
            if col in CATEGORICAL_COLUMNS:
                row[col] = encoded_values[col]
            else:
                row[col] = numerical_values[col]

        df = pd.DataFrame([row], columns=FEATURE_ORDER)

        # --- 5. Apply scaler if it was used during training -------------
        if scaler is not None:
            df[FEATURE_ORDER] = scaler.transform(df[FEATURE_ORDER])

        # --- 6. Predict -------------------------------------------------
        prediction_encoded = model.predict(df)[0]

        # --- 7. Decode prediction back to crop name ---------------------
        crop_name = label_encoder.inverse_transform(
            [int(prediction_encoded)]
        )[0]

        return jsonify({
            "success": True,
            "prediction": crop_name,
        })

    except Exception as exc:
        traceback.print_exc()
        return jsonify({
            "success": False,
            "error": f"Prediction failed: {str(exc)}"
        }), 500


# ---------------------------------------------------------------------------
# Run (development)
# ---------------------------------------------------------------------------
if __name__ == "__main__":
    app.run(debug=True, host="0.0.0.0", port=5000)
