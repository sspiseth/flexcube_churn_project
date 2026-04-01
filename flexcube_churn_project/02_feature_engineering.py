"""
=============================================================
SCRIPT 2: FEATURE ENGINEERING ON FLEXCUBE DATA
=============================================================
Purpose  : Transform raw FlexCube extract into ML features
           using banking-specific churn signals

Key Churn Signals in Banking (FlexCube Context):
  - DAYS_SINCE_LAST_DEBIT    : inactivity = strong churn signal
  - DORMANT_ACCOUNTS         : FlexCube marks dormant accounts
  - ZERO_BALANCE_ACCOUNTS    : customer draining accounts
  - ACTIVE_MONTHS            : engagement breadth over time
  - TOTAL_CHARGES_PAID       : high fees = dissatisfaction signal
  - TENURE_MONTHS            : < 12 months = high early churn risk
  - TOTAL_LOANS              : loan products = retention anchor
  - NUM_PRODUCT_TYPES        : more products = higher stickiness
=============================================================
"""

import pandas as pd
import numpy as np
from sklearn.preprocessing import LabelEncoder, StandardScaler
from sklearn.model_selection import train_test_split
import joblib
import os

# ─────────────────────────────────────────────────────────
# 1. LOAD RAW FLEXCUBE DATA
# ─────────────────────────────────────────────────────────
df = pd.read_csv("data/flexcube_raw_data.csv")
print(f"Loaded: {df.shape[0]:,} rows × {df.shape[1]} columns")
print(f"Churn rate: {df['CHURNED'].mean()*100:.1f}%")

# ─────────────────────────────────────────────────────────
# 2. HANDLE MISSING VALUES
# ─────────────────────────────────────────────────────────
NUMERIC_DEFAULTS = {
    "TENURE_MONTHS"           : 0,
    "TOTAL_ACCOUNTS"          : 0,
    "DORMANT_ACCOUNTS"        : 0,
    "BLOCKED_ACCOUNTS"        : 0,
    "NUM_PRODUCT_TYPES"       : 0,
    "SAVINGS_ACCOUNTS"        : 0,
    "CURRENT_ACCOUNTS"        : 0,
    "TOTAL_BALANCE"           : 0,
    "AVG_BALANCE_PER_ACCOUNT" : 0,
    "MIN_ACCOUNT_BALANCE"     : 0,
    "MAX_ACCOUNT_BALANCE"     : 0,
    "ZERO_BALANCE_ACCOUNTS"   : 0,
    "TOTAL_TXN_COUNT"         : 0,
    "DEBIT_TXN_COUNT"         : 0,
    "CREDIT_TXN_COUNT"        : 0,
    "TOTAL_DEBIT_AMT"         : 0,
    "TOTAL_CREDIT_AMT"        : 0,
    "DAYS_SINCE_LAST_TXN"     : 999,   # 999 = never transacted
    "DAYS_SINCE_LAST_DEBIT"   : 999,
    "ACTIVE_MONTHS"           : 0,
    "TOTAL_CHARGES_PAID"      : 0,
    "CHARGE_EVENTS"           : 0,
    "TOTAL_INTEREST_EARNED"   : 0,
    "TOTAL_LOANS"             : 0,
    "ACTIVE_LOANS"            : 0,
    "LIQUIDATED_LOANS"        : 0,
    "TOTAL_LOAN_OUTSTANDING"  : 0,
    "AGE_YEARS"               : df["AGE_YEARS"].median() if "AGE_YEARS" in df else 35,
}

for col, default in NUMERIC_DEFAULTS.items():
    if col in df.columns:
        df[col] = df[col].fillna(default)

print("✓ Nulls handled")

# ─────────────────────────────────────────────────────────
# 3. FEATURE ENGINEERING — BANKING-SPECIFIC SIGNALS
# ─────────────────────────────────────────────────────────

# ── Activity Features ────────────────────────────────────

# Monthly transaction frequency (how busy is this customer?)
df["AVG_TXN_PER_MONTH"] = np.where(
    df["TENURE_MONTHS"] > 0,
    df["TOTAL_TXN_COUNT"] / df["TENURE_MONTHS"],
    0
).round(2)

# Credit-to-debit ratio (< 1 means more withdrawals than deposits)
df["CREDIT_DEBIT_RATIO"] = np.where(
    df["DEBIT_TXN_COUNT"] > 0,
    df["CREDIT_TXN_COUNT"] / df["DEBIT_TXN_COUNT"],
    0
).round(4)

# Activity coverage ratio: how many months was customer active?
df["ACTIVITY_COVERAGE"] = np.where(
    df["TENURE_MONTHS"] > 0,
    df["ACTIVE_MONTHS"] / df["TENURE_MONTHS"].clip(upper=24),
    0
).round(4)

# ── Balance Features ─────────────────────────────────────

# Average balance per month (wealth indicator)
df["AVG_BALANCE_PER_MONTH"] = np.where(
    df["TENURE_MONTHS"] > 0,
    df["TOTAL_BALANCE"] / df["TENURE_MONTHS"],
    df["TOTAL_BALANCE"]
).round(2)

# Balance declining flag: many zero-balance accounts
df["BALANCE_DRAIN_RATIO"] = np.where(
    df["TOTAL_ACCOUNTS"] > 0,
    df["ZERO_BALANCE_ACCOUNTS"] / df["TOTAL_ACCOUNTS"],
    0
).round(4)

# ── Inactivity Features (strongest churn signals) ────────

# Inactivity tier based on DAYS_SINCE_LAST_DEBIT
df["INACTIVITY_TIER"] = pd.cut(
    df["DAYS_SINCE_LAST_DEBIT"],
    bins   = [-1, 30, 60, 90, 180, 9999],
    labels = [1, 2, 3, 4, 5]        # 5 = most inactive
).astype(int)

# Long dormancy flag (> 90 days no debit = very high churn signal)
df["IS_LONG_DORMANT"]   = (df["DAYS_SINCE_LAST_DEBIT"] >= 90).astype(int)
df["IS_MEDIUM_DORMANT"] = (
    (df["DAYS_SINCE_LAST_DEBIT"] >= 60) &
    (df["DAYS_SINCE_LAST_DEBIT"] < 90)
).astype(int)

# ── Lifecycle Features ───────────────────────────────────

# Early customer (< 12 months = high churn risk period)
df["IS_EARLY_STAGE"]    = (df["TENURE_MONTHS"] < 12).astype(int)

# Mature customer (> 36 months = more stable)
df["IS_MATURE_CUSTOMER"] = (df["TENURE_MONTHS"] >= 36).astype(int)

# Age segment (youth/working-age/senior)
df["AGE_SEGMENT"] = pd.cut(
    df["AGE_YEARS"].fillna(35),
    bins   = [0, 25, 40, 60, 999],
    labels = [1, 2, 3, 4]
).astype(int)

# ── Product Stickiness ───────────────────────────────────

# Multi-product customer (loans + CASA = harder to churn)
df["HAS_LOAN"]          = (df["TOTAL_LOANS"] > 0).astype(int)
df["HAS_ACTIVE_LOAN"]   = (df["ACTIVE_LOANS"] > 0).astype(int)
df["IS_MULTI_PRODUCT"]  = (df["NUM_PRODUCT_TYPES"] >= 2).astype(int)

# Product stickiness score (0–10)
df["STICKINESS_SCORE"] = (
    df["NUM_PRODUCT_TYPES"] * 2
    + df["HAS_ACTIVE_LOAN"] * 3
    + df["IS_MATURE_CUSTOMER"] * 2
    + df["SAVINGS_ACCOUNTS"].clip(upper=1)
    + df["CURRENT_ACCOUNTS"].clip(upper=1)
    + (df["TOTAL_BALANCE"] > 0).astype(int)
).clip(upper=10)

# ── Charges Burden ───────────────────────────────────────

# High charge burden relative to balance (customer frustrated?)
df["CHARGE_TO_BALANCE_RATIO"] = np.where(
    df["TOTAL_BALANCE"] > 0,
    df["TOTAL_CHARGES_PAID"] / df["TOTAL_BALANCE"],
    df["TOTAL_CHARGES_PAID"]
).round(4)

df["IS_HIGH_CHARGE_BURDEN"] = (
    df["CHARGE_TO_BALANCE_RATIO"] > df["CHARGE_TO_BALANCE_RATIO"].quantile(0.75)
).astype(int)

print(f"✓ Engineered {12} new features")

# ─────────────────────────────────────────────────────────
# 4. ENCODE CATEGORICAL COLUMNS
# ─────────────────────────────────────────────────────────
LABEL_ENCODE_COLS = [
    "CUSTOMER_TYPE",      # I, C, B etc.
    "CUSTOMER_CATEGORY",  # RETAIL, SME, CORP etc.
    "NATIONALITY",
]

os.makedirs("models", exist_ok=True)
encoders = {}
for col in LABEL_ENCODE_COLS:
    if col in df.columns:
        le = LabelEncoder()
        df[col + "_ENC"] = le.fit_transform(df[col].fillna("UNKNOWN").astype(str))
        encoders[col] = le
        print(f"  Encoded {col}: {list(le.classes_)[:5]} ...")

joblib.dump(encoders, "models/label_encoders.joblib")
print("✓ Encoders saved → models/label_encoders.joblib")

# ─────────────────────────────────────────────────────────
# 5. DEFINE FINAL FEATURE COLUMNS
# ─────────────────────────────────────────────────────────
FEATURE_COLS = [
    # Customer demographics
    "TENURE_MONTHS",
    "AGE_YEARS",
    "AGE_SEGMENT",
    "CUSTOMER_TYPE_ENC",
    "CUSTOMER_CATEGORY_ENC",

    # Account structure
    "TOTAL_ACCOUNTS",
    "SAVINGS_ACCOUNTS",
    "CURRENT_ACCOUNTS",
    "NUM_PRODUCT_TYPES",
    "DORMANT_ACCOUNTS",
    "BLOCKED_ACCOUNTS",
    "ZERO_BALANCE_ACCOUNTS",

    # Balance
    "TOTAL_BALANCE",
    "AVG_BALANCE_PER_ACCOUNT",
    "AVG_BALANCE_PER_MONTH",
    "BALANCE_DRAIN_RATIO",

    # Transaction activity
    "TOTAL_TXN_COUNT",
    "DEBIT_TXN_COUNT",
    "CREDIT_TXN_COUNT",
    "AVG_TXN_PER_MONTH",
    "CREDIT_DEBIT_RATIO",
    "ACTIVE_MONTHS",
    "ACTIVITY_COVERAGE",

    # Inactivity (STRONGEST SIGNALS)
    "DAYS_SINCE_LAST_TXN",
    "DAYS_SINCE_LAST_DEBIT",
    "INACTIVITY_TIER",
    "IS_LONG_DORMANT",
    "IS_MEDIUM_DORMANT",

    # Charges & interest
    "TOTAL_CHARGES_PAID",
    "CHARGE_EVENTS",
    "TOTAL_INTEREST_EARNED",
    "CHARGE_TO_BALANCE_RATIO",
    "IS_HIGH_CHARGE_BURDEN",

    # Loans / product stickiness
    "TOTAL_LOANS",
    "ACTIVE_LOANS",
    "TOTAL_LOAN_OUTSTANDING",
    "HAS_LOAN",
    "HAS_ACTIVE_LOAN",
    "IS_MULTI_PRODUCT",
    "STICKINESS_SCORE",

    # Lifecycle
    "IS_EARLY_STAGE",
    "IS_MATURE_CUSTOMER",
]

# Keep only columns that exist in df
FEATURE_COLS = [c for c in FEATURE_COLS if c in df.columns]
TARGET_COL   = "CHURNED"

print(f"\n✓ Final feature set: {len(FEATURE_COLS)} features")

# ─────────────────────────────────────────────────────────
# 6. SCALE & SPLIT
# ─────────────────────────────────────────────────────────
X = df[FEATURE_COLS].copy()
y = df[TARGET_COL]

# Fill any remaining NaNs
X = X.fillna(0)

scaler  = StandardScaler()
X_scaled = pd.DataFrame(scaler.fit_transform(X), columns=FEATURE_COLS)

joblib.dump(scaler,       "models/scaler.joblib")
joblib.dump(FEATURE_COLS, "models/feature_cols.joblib")

X_train, X_test, y_train, y_test = train_test_split(
    X_scaled, y, test_size=0.2, random_state=42, stratify=y
)

os.makedirs("data", exist_ok=True)
X_train.to_csv("data/X_train.csv", index=False)
X_test.to_csv ("data/X_test.csv",  index=False)
y_train.to_csv("data/y_train.csv", index=False)
y_test.to_csv ("data/y_test.csv",  index=False)

# Save CIF_ID for the prediction script
df[["CIF_ID"]].to_csv("data/cif_index.csv", index=False)

print(f"✓ Train: {X_train.shape[0]:,} | Test: {X_test.shape[0]:,}")
print(f"✓ Churn in train: {y_train.mean()*100:.1f}%")
print("\nReady for Script 3: Model Training!")
