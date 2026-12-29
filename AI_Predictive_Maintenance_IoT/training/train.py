"""Train leakage-aware AI4I baselines. Download dataset separately via UCI."""
import argparse
from pathlib import Path
import joblib
import pandas as pd
from sklearn.compose import ColumnTransformer
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.metrics import average_precision_score, classification_report
from sklearn.model_selection import train_test_split
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBClassifier
from backend.app.ml import FEATURES

def train(csv_path: str, output: str):
    data = pd.read_csv(csv_path)
    missing = set(FEATURES + ["Machine failure"]) - set(data.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    x = data[FEATURES]
    y = data["Machine failure"].astype(int)
    x_train, x_test, y_train, y_test = train_test_split(x, y, test_size=0.2, stratify=y, random_state=42)
    preprocessor = ColumnTransformer([
        ("numeric", Pipeline([("imputer", SimpleImputer(strategy="median")), ("scale", StandardScaler())]), FEATURES[1:]),
        ("category", OneHotEncoder(handle_unknown="ignore"), ["Type"]),
    ])
    classifier = Pipeline([("preprocessor", preprocessor), ("model", XGBClassifier(n_estimators=180, max_depth=4, learning_rate=0.05, eval_metric="logloss", random_state=42, n_jobs=2, scale_pos_weight=max(1, int((y_train == 0).sum() / max(1, (y_train == 1).sum())))))])
    classifier.fit(x_train, y_train)
    probabilities = classifier.predict_proba(x_test)[:, 1]
    print(classification_report(y_test, probabilities >= 0.5, zero_division=0))
    print("Held-out PR-AUC:", round(average_precision_score(y_test, probabilities), 4))
    anomaly = Pipeline([("preprocessor", preprocessor), ("model", IsolationForest(contamination=0.04, random_state=42))])
    anomaly.fit(x_train.loc[y_train == 0])
    target = Path(output); target.mkdir(parents=True, exist_ok=True)
    joblib.dump(classifier, target / "classifier.joblib")
    joblib.dump(anomaly, target / "anomaly.joblib")
    print("Models saved to", target)

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--csv", default="data/raw/ai4i.csv")
    parser.add_argument("--output", default="models")
    args = parser.parse_args()
    train(args.csv, args.output)
