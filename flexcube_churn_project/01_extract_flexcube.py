"""
=============================================================
SCRIPT 1: EXTRACT CHURN FEATURES FROM FLEXCUBE TABLES
=============================================================
Purpose  : Pull customer + account + transaction data from
           real Oracle FLEXCUBE Universal Banking schema
           tables and build the churn modelling dataset

FLEXCUBE Tables Used:
  STTM_CUSTOMER         → Core customer master (CIF records)
  STTM_CUST_ACCOUNT     → Customer account details (CASA)
  STTB_ACCOUNT          → Internal account balances & status
  ACTB_DAILY_LOG        → Daily transaction accounting entries
  ACTB_ACCBAL_HISTORY   → Historical account balance snapshots
  ICTB_ENTRIES_HISTORY  → Interest & charges entries history
  LNTS_ACCOUNT          → Loan account details (if any)
  STTM_BRANCH           → Branch reference data

Requires : pip install cx_Oracle pandas sqlalchemy
=============================================================
"""

import cx_Oracle
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
import os
import warnings
warnings.filterwarnings("ignore")

# ─────────────────────────────────────────────────────────
# 1. ORACLE / FLEXCUBE CONNECTION
#    Schema is typically named FCUBS or your bank's schema
# ─────────────────────────────────────────────────────────
ORACLE_HOST    = "your_flexcube_host"     # DB server hostname or IP
ORACLE_PORT    = 1521
ORACLE_SERVICE = "FCUBSPRD"               # FlexCube production service name
ORACLE_SCHEMA  = "FCUBS"                  # FlexCube schema (often FCUBS)
ORACLE_USER    = "your_read_only_user"    # Use a READ-ONLY user for safety
ORACLE_PASSWORD = "your_password"

DSN = cx_Oracle.makedsn(
    host         = ORACLE_HOST,
    port         = ORACLE_PORT,
    service_name = ORACLE_SERVICE
)

print("Connecting to FlexCube Oracle DB...")
conn = cx_Oracle.connect(
    user     = ORACLE_USER,
    password = ORACLE_PASSWORD,
    dsn      = DSN
)
print("✓ Connected to FlexCube DB")

# ─────────────────────────────────────────────────────────
# 2. DEFINE LOOKBACK WINDOW
# ─────────────────────────────────────────────────────────
LOOKBACK_MONTHS = 24    # train on 24 months of history
CHURN_WINDOW    = 3     # define churn as: no debit txn in last 3 months

today     = datetime.today()
start_dt  = today - timedelta(days=LOOKBACK_MONTHS * 30)
churn_dt  = today - timedelta(days=CHURN_WINDOW * 30)

print(f"\nLookback window : {start_dt.date()} → {today.date()}")
print(f"Churn threshold : no activity since {churn_dt.date()}")

# ─────────────────────────────────────────────────────────
# 3. QUERY 1: CUSTOMER MASTER
#    STTM_CUSTOMER — CIF (Customer Information File) records
#    Key columns: CIF_ID, CUSTOMER_NAME, CUSTOMER_TYPE,
#                 NATIONALITY, CUSTOMER_CATEGORY,
#                 FROZEN (account frozen flag),
#                 RECORD_STAT (O=Open, C=Closed)
# ─────────────────────────────────────────────────────────
SQL_CUSTOMER = f"""
    SELECT
        c.CIF_ID,
        c.CUSTOMER_NAME,
        c.CUSTOMER_TYPE,           -- I=Individual, C=Corporate
        c.CUSTOMER_CATEGORY,       -- e.g. 'RETAIL', 'SME', 'CORP'
        c.NATIONALITY,
        c.DATE_OF_BIRTH,
        c.FROZEN,                  -- Y=Frozen, N=Active
        c.RECORD_STAT,             -- O=Open, C=Closed
        c.MOD_DT AS LAST_MODIFIED,
        TRUNC(MONTHS_BETWEEN(SYSDATE, c.DATE_OF_BIRTH) / 12) AS AGE_YEARS,
        TRUNC(MONTHS_BETWEEN(SYSDATE,
            (SELECT MIN(OPEN_DATE)
             FROM {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
             WHERE ca.CIF_ID = c.CIF_ID))
        ) AS TENURE_MONTHS
    FROM
        {ORACLE_SCHEMA}.STTM_CUSTOMER c
    WHERE
        c.RECORD_STAT = 'O'        -- Open customers only
        AND c.FROZEN = 'N'
"""

print("\nExtracting STTM_CUSTOMER...")
df_cust = pd.read_sql(SQL_CUSTOMER, con=conn)
print(f"  → {len(df_cust):,} active customers")

# ─────────────────────────────────────────────────────────
# 4. QUERY 2: CASA ACCOUNT DETAILS
#    STTM_CUST_ACCOUNT — Current & Savings Account master
#    Key columns: ACCOUNT_NO, CIF_ID, AC_STAT_BLOCK,
#                 AC_STAT_FROZEN, AC_STAT_DORMANT,
#                 ACCOUNT_CLASS, CCY_CODE, OPEN_DATE
# ─────────────────────────────────────────────────────────
SQL_ACCOUNTS = f"""
    SELECT
        ca.CIF_ID,
        COUNT(DISTINCT ca.ACCOUNT_NO)               AS TOTAL_ACCOUNTS,
        SUM(CASE WHEN ca.AC_STAT_DORMANT = 'Y'
                 THEN 1 ELSE 0 END)                 AS DORMANT_ACCOUNTS,
        SUM(CASE WHEN ca.AC_STAT_BLOCK = 'Y'
                 THEN 1 ELSE 0 END)                 AS BLOCKED_ACCOUNTS,
        COUNT(DISTINCT ca.ACCOUNT_CLASS)             AS NUM_PRODUCT_TYPES,
        COUNT(DISTINCT CASE
                WHEN ca.ACCOUNT_CLASS LIKE 'SB%'
                OR ca.ACCOUNT_CLASS LIKE 'SAV%'
                THEN ca.ACCOUNT_NO END)             AS SAVINGS_ACCOUNTS,
        COUNT(DISTINCT CASE
                WHEN ca.ACCOUNT_CLASS LIKE 'CA%'
                OR ca.ACCOUNT_CLASS LIKE 'CUR%'
                THEN ca.ACCOUNT_NO END)             AS CURRENT_ACCOUNTS,
        MIN(ca.OPEN_DATE)                            AS FIRST_ACCOUNT_DATE,
        MAX(ca.OPEN_DATE)                            AS LATEST_ACCOUNT_DATE
    FROM
        {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
    WHERE
        ca.RECORD_STAT = 'O'
    GROUP BY
        ca.CIF_ID
"""

print("Extracting STTM_CUST_ACCOUNT...")
df_accts = pd.read_sql(SQL_ACCOUNTS, con=conn)
print(f"  → {len(df_accts):,} customers with accounts")

# ─────────────────────────────────────────────────────────
# 5. QUERY 3: CURRENT BALANCES
#    STTB_ACCOUNT — Internal live account balance table
#    Key columns: ACCOUNT_NO, CIF_ID, CURR_NO,
#                 ACCOUNT_CLASS, ACY_CLOSING_BAL (balance)
# ─────────────────────────────────────────────────────────
SQL_BALANCES = f"""
    SELECT
        ca.CIF_ID,
        SUM(ABS(ab.ACY_CLOSING_BAL))                AS TOTAL_BALANCE,
        AVG(ABS(ab.ACY_CLOSING_BAL))                AS AVG_BALANCE_PER_ACCOUNT,
        MIN(ab.ACY_CLOSING_BAL)                     AS MIN_ACCOUNT_BALANCE,
        MAX(ab.ACY_CLOSING_BAL)                     AS MAX_ACCOUNT_BALANCE,
        SUM(CASE WHEN ab.ACY_CLOSING_BAL <= 0
                 THEN 1 ELSE 0 END)                 AS ZERO_BALANCE_ACCOUNTS
    FROM
        {ORACLE_SCHEMA}.STTB_ACCOUNT ab
        JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
          ON ab.ACCOUNT_NO = ca.ACCOUNT_NO
    GROUP BY
        ca.CIF_ID
"""

print("Extracting STTB_ACCOUNT (balances)...")
df_bal = pd.read_sql(SQL_BALANCES, con=conn)
print(f"  → {len(df_bal):,} customers with balance data")

# ─────────────────────────────────────────────────────────
# 6. QUERY 4: TRANSACTION ACTIVITY
#    ACTB_DAILY_LOG — Daily accounting entries (live)
#    ACTB_HISTORY   — Older entries (> 1 month old)
#    Key columns: ACCOUNT_NO, TXN_DT, DRCR_IND,
#                 LCY_AMOUNT, TXN_CODE
#
#    NOTE: Use ACVW_ALL_AC_ENTRIES view to query both
#    ACTB_DAILY_LOG and ACTB_HISTORY in one shot
# ─────────────────────────────────────────────────────────
SQL_TRANSACTIONS = f"""
    SELECT
        ca.CIF_ID,
        COUNT(t.ACCOUNT_NO)                          AS TOTAL_TXN_COUNT,
        COUNT(CASE WHEN t.DRCR_IND = 'D'
                   THEN 1 END)                       AS DEBIT_TXN_COUNT,
        COUNT(CASE WHEN t.DRCR_IND = 'C'
                   THEN 1 END)                       AS CREDIT_TXN_COUNT,
        SUM(CASE WHEN t.DRCR_IND = 'D'
                 THEN t.LCY_AMOUNT ELSE 0 END)       AS TOTAL_DEBIT_AMT,
        SUM(CASE WHEN t.DRCR_IND = 'C'
                 THEN t.LCY_AMOUNT ELSE 0 END)       AS TOTAL_CREDIT_AMT,
        MAX(t.TXN_DT)                                AS LAST_TXN_DATE,
        MAX(CASE WHEN t.DRCR_IND = 'D'
                 THEN t.TXN_DT END)                  AS LAST_DEBIT_DATE,
        TRUNC(SYSDATE - MAX(t.TXN_DT))              AS DAYS_SINCE_LAST_TXN,
        TRUNC(SYSDATE - MAX(CASE WHEN t.DRCR_IND='D'
                                 THEN t.TXN_DT END)) AS DAYS_SINCE_LAST_DEBIT,
        COUNT(DISTINCT TRUNC(t.TXN_DT, 'MM'))        AS ACTIVE_MONTHS
    FROM
        {ORACLE_SCHEMA}.ACVW_ALL_AC_ENTRIES t     -- view: daily_log + history
        JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
          ON t.ACCOUNT_NO = ca.ACCOUNT_NO
    WHERE
        t.TXN_DT >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}', 'DD-MON-YYYY')
    GROUP BY
        ca.CIF_ID
"""

print("Extracting ACVW_ALL_AC_ENTRIES (transactions)...")
df_txn = pd.read_sql(SQL_TRANSACTIONS, con=conn)
print(f"  → {len(df_txn):,} customers with transaction history")

# ─────────────────────────────────────────────────────────
# 7. QUERY 5: INTEREST & CHARGES
#    ICTB_ENTRIES_HISTORY — Interest & charge postings
#    Key columns: ACCOUNT_NO, BOOKING_DATE,
#                 AMOUNT, DRCR_IND
# ─────────────────────────────────────────────────────────
SQL_INTEREST = f"""
    SELECT
        ca.CIF_ID,
        SUM(CASE WHEN ie.DRCR_IND = 'D'
                 THEN ie.AMOUNT ELSE 0 END)          AS TOTAL_CHARGES_PAID,
        COUNT(CASE WHEN ie.DRCR_IND = 'D'
                   THEN 1 END)                       AS CHARGE_EVENTS,
        SUM(CASE WHEN ie.DRCR_IND = 'C'
                 THEN ie.AMOUNT ELSE 0 END)          AS TOTAL_INTEREST_EARNED
    FROM
        {ORACLE_SCHEMA}.ICTB_ENTRIES_HISTORY ie
        JOIN {ORACLE_SCHEMA}.STTM_CUST_ACCOUNT ca
          ON ie.ACCOUNT_NO = ca.ACCOUNT_NO
    WHERE
        ie.BOOKING_DATE >= TO_DATE('{start_dt.strftime('%d-%b-%Y')}', 'DD-MON-YYYY')
    GROUP BY
        ca.CIF_ID
"""

print("Extracting ICTB_ENTRIES_HISTORY (charges)...")
df_interest = pd.read_sql(SQL_INTEREST, con=conn)
print(f"  → {len(df_interest):,} customers with interest/charge records")

# ─────────────────────────────────────────────────────────
# 8. QUERY 6: LOAN ACCOUNTS (churn signal if loan closed)
#    LNTS_ACCOUNT — Loan account master
#    Key columns: CIF_ID, ACCOUNT_NO, PRODUCT,
#                 LOAN_STATUS, MATURITY_DATE
# ─────────────────────────────────────────────────────────
SQL_LOANS = f"""
    SELECT
        la.CIF_ID,
        COUNT(la.ACCOUNT_NO)                         AS TOTAL_LOANS,
        COUNT(CASE WHEN la.LOAN_STATUS = 'A'
                   THEN 1 END)                       AS ACTIVE_LOANS,
        COUNT(CASE WHEN la.LOAN_STATUS = 'L'
                   THEN 1 END)                       AS LIQUIDATED_LOANS,
        SUM(la.PRINCIPAL_OUTSTANDING)                AS TOTAL_LOAN_OUTSTANDING
    FROM
        {ORACLE_SCHEMA}.LNTS_ACCOUNT la
    GROUP BY
        la.CIF_ID
"""

print("Extracting LNTS_ACCOUNT (loans)...")
try:
    df_loans = pd.read_sql(SQL_LOANS, con=conn)
    print(f"  → {len(df_loans):,} customers with loan records")
except Exception as e:
    print(f"  → Loans table not available: {e}. Skipping.")
    df_loans = pd.DataFrame(columns=["CIF_ID"])

conn.close()
print("\n✓ All queries complete. Oracle connection closed.")

# ─────────────────────────────────────────────────────────
# 9. JOIN ALL DATASETS ON CIF_ID
# ─────────────────────────────────────────────────────────
print("\nMerging datasets on CIF_ID...")
df = df_cust.copy()
df = df.merge(df_accts,    on="CIF_ID", how="left")
df = df.merge(df_bal,      on="CIF_ID", how="left")
df = df.merge(df_txn,      on="CIF_ID", how="left")
df = df.merge(df_interest, on="CIF_ID", how="left")
df = df.merge(df_loans,    on="CIF_ID", how="left")

print(f"✓ Combined dataset: {df.shape[0]:,} rows × {df.shape[1]} columns")

# ─────────────────────────────────────────────────────────
# 10. CREATE CHURN LABEL
#     Churn = customer has NO debit transaction in the
#     last CHURN_WINDOW months (3 months default)
#     OR account is dormant
# ─────────────────────────────────────────────────────────
df["CHURNED"] = (
    (df["DAYS_SINCE_LAST_DEBIT"] >= CHURN_WINDOW * 30) |
    (df["DORMANT_ACCOUNTS"] > 0) |
    (df["DAYS_SINCE_LAST_TXN"].isna())
).astype(int)

print(f"\n── Churn Label Summary ──────────────────────")
print(f"Total customers : {len(df):,}")
print(f"Churned (1)     : {df['CHURNED'].sum():,}  ({df['CHURNED'].mean()*100:.1f}%)")
print(f"Active  (0)     : {(df['CHURNED']==0).sum():,}  ({(df['CHURNED']==0).mean()*100:.1f}%)")

# ─────────────────────────────────────────────────────────
# 11. SAVE RAW EXTRACT
# ─────────────────────────────────────────────────────────
os.makedirs("data", exist_ok=True)
df.to_csv("data/flexcube_raw_data.csv", index=False)
print(f"\n✓ Saved → data/flexcube_raw_data.csv")
print(f"\nProceed to Script 2: Feature Engineering")
