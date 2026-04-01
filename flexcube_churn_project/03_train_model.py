"""
=============================================================
SCRIPT 3: TRAIN CHURN MODEL ON FLEXCUBE DATA
=============================================================
Purpose : Train, compare, and save best classifier
          on FlexCube-extracted banking features
=============================================================
"""

import pandas as pd
import numpy as np
import joblib, os, warnings
warnings.filterwarnings("ignore")

from sklearn.linear_model   import LogisticRegression
from sklearn.ensemble       import RandomForestClassifier, GradientBoostingClassifier
from xgboost                import XGBClassifier
from sklearn.metrics        import (
    classification_report, roc_auc_score,
    roc_curve, f1_score, confusion_matrix
)
from imblearn.over_sampling import SMOTE
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import seaborn as sns

# ─────────────────────────────────────────────────────────
# 1. LOAD DATA
# ─────────────────────────────────────────────────────────
X_train = pd.read_csv("data/X_train.csv")
X_test  = pd.read_csv("data/X_test.csv")
y_train = pd.read_csv("data/y_train.csv").squeeze()
y_test  = pd.read_csv("data/y_test.csv").squeeze()
FEATURE_COLS = joblib.load("models/feature_cols.joblib")

print(f"Train: {X_train.shape} | Churn rate: {y_train.mean()*100:.1f}%")

# ─────────────────────────────────────────────────────────
# 2. SMOTE — handle class imbalance
# ─────────────────────────────────────────────────────────
smote = SMOTE(random_state=42)
X_bal, y_bal = smote.fit_resample(X_train, y_train)
print(f"After SMOTE: {X_bal.shape[0]:,} samples (balanced)")

# ─────────────────────────────────────────────────────────
# 3. MODELS
# ─────────────────────────────────────────────────────────
MODELS = {
    "Logistic Regression": LogisticRegression(
        max_iter=1000, C=0.5, random_state=42),

    "Random Forest": RandomForestClassifier(
        n_estimators=300, max_depth=12,
        min_samples_leaf=5, class_weight="balanced",
        random_state=42, n_jobs=-1),

    "Gradient Boosting": GradientBoostingClassifier(
        n_estimators=200, learning_rate=0.05,
        max_depth=5, random_state=42),

    "XGBoost": XGBClassifier(
        n_estimators=300, learning_rate=0.05,
        max_depth=6, subsample=0.8,
        colsample_bytree=0.8,
        use_label_encoder=False,
        eval_metric="logloss",
        random_state=42)
}

# ─────────────────────────────────────────────────────────
# 4. TRAIN & EVALUATE
# ─────────────────────────────────────────────────────────
results = {}
print("\n── Model Comparison ─────────────────────────────────")

for name, model in MODELS.items():
    print(f"\nTraining {name}...")
    model.fit(X_bal, y_bal)

    y_pred      = model.predict(X_test)
    y_prob      = model.predict_proba(X_test)[:, 1]
    auc         = roc_auc_score(y_test, y_prob)
    f1          = f1_score(y_test, y_pred)

    results[name] = dict(model=model, auc=auc, f1=f1,
                         y_pred=y_pred, y_prob=y_prob)
    print(f"  AUC={auc:.4f}  F1={f1:.4f}")
    print(classification_report(y_test, y_pred,
          target_names=["Active", "Churned"], digits=3))

# ─────────────────────────────────────────────────────────
# 5. BEST MODEL
# ─────────────────────────────────────────────────────────
best_name = max(results, key=lambda k: results[k]["auc"])
best      = results[best_name]
print(f"\n🏆 Best: {best_name}  AUC={best['auc']:.4f}  F1={best['f1']:.4f}")

os.makedirs("models", exist_ok=True)
joblib.dump(best["model"], "models/churn_model.joblib")
print("✓ Model saved → models/churn_model.joblib")

# ─────────────────────────────────────────────────────────
# 6. FEATURE IMPORTANCE PLOT
# ─────────────────────────────────────────────────────────
os.makedirs("outputs", exist_ok=True)

if hasattr(best["model"], "feature_importances_"):
    imp = pd.Series(best["model"].feature_importances_,
                    index=FEATURE_COLS).sort_values(ascending=False)

    print(f"\nTop 15 Churn Drivers (FlexCube Features):")
    print(imp.head(15).to_string())

    fig, ax = plt.subplots(figsize=(11, 7))
    colors  = ["#ef4444" if i < 5 else "#7c3aed" if i < 10 else "#94a3b8"
               for i in range(15)]
    imp.head(15).plot(kind="barh", ax=ax, color=colors[::-1])
    ax.invert_yaxis()
    ax.set_title(f"Top 15 FlexCube Churn Features — {best_name}",
                 fontsize=14, fontweight="bold")
    ax.set_xlabel("Feature Importance Score")
    ax.axvline(imp.head(15).mean(), color="#f59e0b",
               linestyle="--", alpha=0.7, label="Mean importance")
    ax.legend()
    plt.tight_layout()
    plt.savefig("outputs/feature_importance.png", dpi=150, bbox_inches="tight")
    print("✓ Feature importance → outputs/feature_importance.png")

# ─────────────────────────────────────────────────────────
# 7. ROC CURVE
# ─────────────────────────────────────────────────────────
COLORS = ["#00d4ff", "#7c3aed", "#f59e0b", "#10b981"]
fig, ax = plt.subplots(figsize=(8, 6))
for (name, r), color in zip(results.items(), COLORS):
    fpr, tpr, _ = roc_curve(y_test, r["y_prob"])
    ax.plot(fpr, tpr, label=f"{name} (AUC={r['auc']:.3f})", color=color, lw=2)
ax.plot([0,1],[0,1],"k--", alpha=0.4)
ax.set(xlabel="False Positive Rate", ylabel="True Positive Rate",
       title="ROC Curve — FlexCube Churn Models")
ax.legend(fontsize=10)
plt.tight_layout()
plt.savefig("outputs/roc_curve.png", dpi=150, bbox_inches="tight")
print("✓ ROC curve → outputs/roc_curve.png")

# ─────────────────────────────────────────────────────────
# 8. CONFUSION MATRIX
# ─────────────────────────────────────────────────────────
cm  = confusion_matrix(y_test, best["y_pred"])
fig, ax = plt.subplots(figsize=(5, 4))
sns.heatmap(cm, annot=True, fmt="d", cmap="RdPu",
            xticklabels=["Active","Churned"],
            yticklabels=["Active","Churned"], ax=ax)
ax.set(title=f"Confusion Matrix — {best_name}",
       xlabel="Predicted", ylabel="Actual")
plt.tight_layout()
plt.savefig("outputs/confusion_matrix.png", dpi=150, bbox_inches="tight")
print("✓ Confusion matrix → outputs/confusion_matrix.png\n")
print("All done! Run Script 4 to generate predictions for Power BI.")
