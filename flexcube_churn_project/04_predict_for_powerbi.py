"""
=============================================================
SCRIPT 4: SCORE FLEXCUBE CUSTOMERS → POWER BI CSV
=============================================================
Purpose : Re-query FlexCube for ALL active customers,
          run them through the saved model, and export
          a scored CSV that Power BI imports as a table.

Run this on a schedule: daily or weekly via Windows
Task Scheduler or a cron job on the database server.

FlexCube Tables:
  STTM_CUSTOMER         → CIF master (names, category)
  STTM_CUST_ACCOUNT     → Account details (for joining)
  STTB_ACCOUNT          → Live balances
  ACVW_ALL_AC_ENTRIES   → Transactions (daily_log + history)
  ICTB_ENTRIES_HISTORY  → Charges/interest
  LNTS_ACCOUNT          → Loan accounts
=============================================================
"""

import cx_Oracle
import pandas as pd
import numpy as np
import joblib, os
from datetime import datetime, timedelta

# ─────────────────────────────────────────────────────────
# 1. CONNECTION
# ─────────────────────────────────────────────────────────
ORACLE_HOST    = "your_flexcube_host"
ORACLE_PORT    = 1521
ORACLE_SERVICE = "FCUBSPRD"
ORACLE_SCHEMA  = "FCUBS"
ORACLE_USER    = "your_read_only_user"
ORACLE_PASSWORD = "your_password"

DSN = cx_Oracle.makedsn(ORACLE_HOST, ORACLE_PORT, service_name=ORACLE_SERVICE)

today      = datetime.today()
start_dt   = today - timedelta(days=24 * 30)   # 24-month lookback

print(f"Scoring run: {today.strftime('%Y-%m-%d %H:%M')}")
print("Connecting to FlexCube...")
conn = cx_Oracle.connect(user=ORACLE_USER, password=ORACLE_PASSWORD, dsn=DSN)
print("✓ Connected")

# ─────────────────────────────────────────────────────────
# 2. PULL CURRENT ACTIVE CUSTOMERS WITH CONTACT INFO
#    (same joins as Script 1, plus display columns)
# ─────────────────────────────────────────────────────────
SQL_SCORE = f"""
    SELECT
        c.CIF_ID,
        c.CUSTOMER_NAME,
        c.CUSTOMER_TYPE,
        c.CUSTOMER_CATEGORY,
        c.NATIONALITY,
        c.DATE_OF_BIRTH,
        TRUNC(MONTHS_BETWEEN(SYSDATE, c.DATE_OF_BIRTH)/12) AS AGE_YEARS,
        TRUNC(MONTHS_BETWEEN(SYSDATE,
            (SELECT MIN(OPEN_DATE) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca0
             WHERE ca0.CIF_ID = c.CIF_ID))
        ) AS TENURE_MONTHS,

        -- Account aggregates
        (SELECT COUNT(*) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID AND ca.RECORD_STAT='O')   AS TOTAL_ACCOUNTS,
        (SELECT COUNT(*) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID AND ca.AC_STAT_DORMANT='Y') AS DORMANT_ACCOUNTS,
        (SELECT COUNT(*) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID AND ca.AC_STAT_BLOCK='Y')  AS BLOCKED_ACCOUNTS,
        (SELECT COUNT(DISTINCT ca.ACCOUNT_CLASS)
         FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID AND ca.RECORD_STAT='O')   AS NUM_PRODUCT_TYPES,
        (SELECT COUNT(*) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID
         AND (ca.ACCOUNT_CLASS LIKE 'SB%' OR ca.ACCOUNT_CLASS LIKE 'SAV%')) AS SAVINGS_ACCOUNTS,
        (SELECT COUNT(*) FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID
         AND (ca.ACCOUNT_CLASS LIKE 'CA%' OR ca.ACCOUNT_CLASS LIKE 'CUR%')) AS CURRENT_ACCOUNTS,

        -- Balance aggregates
        (SELECT NVL(SUM(ABS(ab.ACY_CLOSING_BAL)),0)
         FROM {ORACLE_SCHEMA}.STTB_ACCOUNT ab
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ab.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID)                           AS TOTAL_BALANCE,
        (SELECT NVL(AVG(ABS(ab.ACY_CLOSING_BAL)),0)
         FROM {ORACLE_SCHEMA}.STTB_ACCOUNT ab
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ab.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID)                           AS AVG_BALANCE_PER_ACCOUNT,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.STTB_ACCOUNT ab
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ab.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID
         AND ab.ACY_CLOSING_BAL <= 0)                          AS ZERO_BALANCE_ACCOUNTS,

        -- Transaction aggregates (last 24 months)
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID
         AND t.TXN_DT >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS TOTAL_TXN_COUNT,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND t.DRCR_IND='D'
         AND t.TXN_DT >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS DEBIT_TXN_COUNT,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND t.DRCR_IND='C'
         AND t.TXN_DT >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS CREDIT_TXN_COUNT,
        (SELECT NVL(TRUNC(SYSDATE - MAX(t.TXN_DT)), 999)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID)                           AS DAYS_SINCE_LAST_TXN,
        (SELECT NVL(TRUNC(SYSDATE - MAX(t.TXN_DT)), 999)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND t.DRCR_IND='D')        AS DAYS_SINCE_LAST_DEBIT,
        (SELECT NVL(COUNT(DISTINCT TRUNC(t.TXN_DT,'MM')), 0)
         FROM {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON t.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID
         AND t.TXN_DT >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS ACTIVE_MONTHS,

        -- Charges
        (SELECT NVL(SUM(ie.AMOUNT),0)
         FROM {ORACLE_SCHEMA}.ICTB_ENTRIES_HISTORY ie
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ie.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND ie.DRCR_IND='D'
         AND ie.BOOKING_DATE >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS TOTAL_CHARGES_PAID,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.ICTB_ENTRIES_HISTORY ie
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ie.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND ie.DRCR_IND='D'
         AND ie.BOOKING_DATE >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS CHARGE_EVENTS,
        (SELECT NVL(SUM(ie.AMOUNT),0)
         FROM {ORACLE_SCHEMA}.ICTB_ENTRIES_HISTORY ie
         JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca ON ie.ACCOUNT_NO=ca.ACCOUNT_NO
         WHERE ca.CIF_ID = c.CIF_ID AND ie.DRCR_IND='C'
         AND ie.BOOKING_DATE >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}','DD-MON-YYYY')) AS TOTAL_INTEREST_EARNED,

        -- Loans
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.LNTS_ACCOUNT la
         WHERE la.CIF_ID = c.CIF_ID)                           AS TOTAL_LOANS,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.LNTS_ACCOUNT la
         WHERE la.CIF_ID = c.CIF_ID AND la.LOAN_STATUS='A')    AS ACTIVE_LOANS,
        (SELECT NVL(COUNT(*),0)
         FROM {ORACLE_SCHEMA}.LNTS_ACCOUNT la
         WHERE la.CIF_ID = c.CIF_ID AND la.LOAN_STATUS='L')    AS LIQUIDATED_LOANS,
        (SELECT NVL(SUM(la.PRINCIPAL_OUTSTANDING),0)
         FROM {ORACLE_SCHEMA}.LNTS_ACCOUNT la
         WHERE la.CIF_ID = c.CIF_ID)                           AS TOTAL_LOAN_OUTSTANDING,

        -- Branch info for dashboard filtering
        (SELECT MIN(ca.BRANCH_CODE)
         FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
         WHERE ca.CIF_ID = c.CIF_ID)                           AS PRIMARY_BRANCH,
        (SELECT b.BRANCH_NAME
         FROM {ORACLE_SCHEMA}.STTM_BRANCH b
         WHERE b.BRANCH_CODE = (
             SELECT MIN(ca.BRANCH_CODE)
             FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
             WHERE ca.CIF_ID = c.CIF_ID))                      AS BRANCH_NAME

    FROM
        {ORACLE_SCHEMA}.STTM_CUSTOMER c
    WHERE
        c.RECORD_STAT = 'O'
        AND c.FROZEN = 'N'
"""

print("Running scoring query on FlexCube...")
df = pd.read_sql(SQL_SCORE, con=conn)
conn.close()
print(f"✓ Loaded {len(df):,} active customers from FlexCube")

# ─────────────────────────────────────────────────────────
# 3. APPLY SAME FEATURE ENGINEERING AS TRAINING
# ─────────────────────────────────────────────────────────
model        = joblib.load("models/churn_model.joblib")
scaler       = joblib.load("models/scaler.joblib")
encoders     = joblib.load("models/label_encoders.joblib")
FEATURE_COLS = joblib.load("models/feature_cols.joblib")

# Fill nulls
NUM_DEFAULTS = {
    "TENURE_MONTHS": 0, "TOTAL_ACCOUNTS": 0, "DORMANT_ACCOUNTS": 0,
    "BLOCKED_ACCOUNTS": 0, "NUM_PRODUCT_TYPES": 0, "SAVINGS_ACCOUNTS": 0,
    "CURRENT_ACCOUNTS": 0, "TOTAL_BALANCE": 0, "AVG_BALANCE_PER_ACCOUNT": 0,
    "ZERO_BALANCE_ACCOUNTS": 0, "TOTAL_TXN_COUNT": 0, "DEBIT_TXN_COUNT": 0,
    "CREDIT_TXN_COUNT": 0, "DAYS_SINCE_LAST_TXN": 999, "DAYS_SINCE_LAST_DEBIT": 999,
    "ACTIVE_MONTHS": 0, "TOTAL_CHARGES_PAID": 0, "CHARGE_EVENTS": 0,
    "TOTAL_INTEREST_EARNED": 0, "TOTAL_LOANS": 0, "ACTIVE_LOANS": 0,
    "LIQUIDATED_LOANS": 0, "TOTAL_LOAN_OUTSTANDING": 0,
    "AGE_YEARS": df["AGE_YEARS"].median() if "AGE_YEARS" in df else 35,
}
for col, val in NUM_DEFAULTS.items():
    if col in df.columns:
        df[col] = df[col].fillna(val)

# Encode categoricals using saved encoders
for col, le in encoders.items():
    if col in df.columns:
        df[col + "_ENC"] = df[col].apply(
            lambda x: le.transform([str(x)])[0]
            if str(x) in le.classes_ else -1
        )

# Re-engineer features (SAME as Script 2)
df["AVG_TXN_PER_MONTH"]       = np.where(df["TENURE_MONTHS"]>0, df["TOTAL_TXN_COUNT"]/df["TENURE_MONTHS"], 0).round(2)
df["CREDIT_DEBIT_RATIO"]      = np.where(df["DEBIT_TXN_COUNT"]>0, df["CREDIT_TXN_COUNT"]/df["DEBIT_TXN_COUNT"], 0).round(4)
df["ACTIVITY_COVERAGE"]       = np.where(df["TENURE_MONTHS"]>0, df["ACTIVE_MONTHS"]/df["TENURE_MONTHS"].clip(upper=24), 0).round(4)
df["AVG_BALANCE_PER_MONTH"]   = np.where(df["TENURE_MONTHS"]>0, df["TOTAL_BALANCE"]/df["TENURE_MONTHS"], df["TOTAL_BALANCE"]).round(2)
df["BALANCE_DRAIN_RATIO"]     = np.where(df["TOTAL_ACCOUNTS"]>0, df["ZERO_BALANCE_ACCOUNTS"]/df["TOTAL_ACCOUNTS"], 0).round(4)
df["INACTIVITY_TIER"]         = pd.cut(df["DAYS_SINCE_LAST_DEBIT"], bins=[-1,30,60,90,180,9999], labels=[1,2,3,4,5]).astype(int)
df["IS_LONG_DORMANT"]         = (df["DAYS_SINCE_LAST_DEBIT"] >= 90).astype(int)
df["IS_MEDIUM_DORMANT"]       = ((df["DAYS_SINCE_LAST_DEBIT"]>=60)&(df["DAYS_SINCE_LAST_DEBIT"]<90)).astype(int)
df["IS_EARLY_STAGE"]          = (df["TENURE_MONTHS"] < 12).astype(int)
df["IS_MATURE_CUSTOMER"]      = (df["TENURE_MONTHS"] >= 36).astype(int)
df["AGE_SEGMENT"]             = pd.cut(df["AGE_YEARS"].fillna(35), bins=[0,25,40,60,999], labels=[1,2,3,4]).astype(int)
df["HAS_LOAN"]                = (df["TOTAL_LOANS"] > 0).astype(int)
df["HAS_ACTIVE_LOAN"]         = (df["ACTIVE_LOANS"] > 0).astype(int)
df["IS_MULTI_PRODUCT"]        = (df["NUM_PRODUCT_TYPES"] >= 2).astype(int)
df["STICKINESS_SCORE"]        = (df["NUM_PRODUCT_TYPES"]*2 + df["HAS_ACTIVE_LOAN"]*3 + df["IS_MATURE_CUSTOMER"]*2 + df["SAVINGS_ACCOUNTS"].clip(upper=1) + df["CURRENT_ACCOUNTS"].clip(upper=1) + (df["TOTAL_BALANCE"]>0).astype(int)).clip(upper=10)
df["CHARGE_TO_BALANCE_RATIO"] = np.where(df["TOTAL_BALANCE"]>0, df["TOTAL_CHARGES_PAID"]/df["TOTAL_BALANCE"], df["TOTAL_CHARGES_PAID"]).round(4)
df["IS_HIGH_CHARGE_BURDEN"]   = (df["CHARGE_TO_BALANCE_RATIO"] > df["CHARGE_TO_BALANCE_RATIO"].quantile(0.75)).astype(int)

# Scale
X = df[FEATURE_COLS].fillna(0)
X_scaled = scaler.transform(X)

# ─────────────────────────────────────────────────────────
# 4. SCORE
# ─────────────────────────────────────────────────────────
churn_prob = model.predict_proba(X_scaled)[:, 1]
df["CHURN_PROBABILITY"] = (churn_prob * 100).round(1)

# ─────────────────────────────────────────────────────────
# 5. RISK TIER & RETENTION ACTIONS
# ─────────────────────────────────────────────────────────
def risk_tier(p):
    return "High Risk" if p>=70 else "Medium Risk" if p>=40 else "Low Risk"

def retention_action(row):
    p = row["CHURN_PROBABILITY"]
    if p >= 70:
        if row.get("HAS_ACTIVE_LOAN", 0) == 1:
            return "🔴 Loan customer at risk — contact RM immediately, review loan terms or offer rate reduction"
        elif row.get("TOTAL_BALANCE", 0) > 10000:
            return "🔴 High-value customer — assign dedicated relationship manager, offer premium product upgrade"
        else:
            return "🔴 Assign account manager — offer fee waiver or product bundle discount"
    elif p >= 40:
        if row.get("IS_EARLY_STAGE", 0) == 1:
            return "🟡 New customer showing risk — schedule onboarding call, offer savings product bundle"
        elif row.get("DORMANT_ACCOUNTS", 0) > 0:
            return "🟡 Dormant account detected — send reactivation incentive (bonus interest or cashback)"
        else:
            return "🟡 Send personalized retention offer — loyalty bonus or fee waiver for active month"
    else:
        if row.get("IS_MULTI_PRODUCT", 0) == 0:
            return "🟢 Cross-sell opportunity — offer savings, FD, or loan product to deepen relationship"
        else:
            return "🟢 Healthy customer — automated check-in, reward loyalty with points or bonus interest"

df["RISK_TIER"]         = df["CHURN_PROBABILITY"].apply(risk_tier)
df["RETENTION_ACTION"]  = df.apply(retention_action, axis=1)
df["SCORED_AT"]         = today.strftime("%Y-%m-%d %H:%M")

# ─────────────────────────────────────────────────────────
# 6. EXPORT TO CSV FOR POWER BI
# ─────────────────────────────────────────────────────────
EXPORT_COLS = [
    "CIF_ID", "CUSTOMER_NAME", "CUSTOMER_TYPE", "CUSTOMER_CATEGORY",
    "NATIONALITY", "AGE_YEARS", "TENURE_MONTHS",
    "PRIMARY_BRANCH", "BRANCH_NAME",
    "TOTAL_ACCOUNTS", "DORMANT_ACCOUNTS", "TOTAL_BALANCE",
    "AVG_BALANCE_PER_ACCOUNT", "TOTAL_TXN_COUNT",
    "DAYS_SINCE_LAST_TXN", "DAYS_SINCE_LAST_DEBIT",
    "ACTIVE_MONTHS", "TOTAL_CHARGES_PAID", "TOTAL_LOANS",
    "ACTIVE_LOANS", "TOTAL_LOAN_OUTSTANDING",
    "CHURN_PROBABILITY", "RISK_TIER", "RETENTION_ACTION",
    "STICKINESS_SCORE", "IS_LONG_DORMANT", "SCORED_AT"
]
EXPORT_COLS = [c for c in EXPORT_COLS if c in df.columns]

os.makedirs("outputs", exist_ok=True)
OUT = "outputs/flexcube_churn_predictions.csv"
df[EXPORT_COLS].sort_values("CHURN_PROBABILITY", ascending=False).to_csv(OUT, index=False)

print(f"\n✓ Saved predictions → {OUT}")
print(f"\n── Summary ─────────────────────────────────────────")
print(df["RISK_TIER"].value_counts().to_string())
print(f"\nTop 10 At-Risk Customers:")
print(df[["CIF_ID","CUSTOMER_NAME","CHURN_PROBABILITY","RISK_TIER"]]
      .head(10).to_string(index=False))
print(f"\n→ Import '{OUT}' into Power BI via Get Data → Text/CSV")
