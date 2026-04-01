# FlexCube Churn Prediction — Setup Guide
### Oracle FLEXCUBE Universal Banking → Python ML → Power BI

---

## 📋 FlexCube Tables Used

| Table | Module | Purpose in Model |
|---|---|---|
| `STTM_CUSTOMER` | CIS | Customer master — CIF_ID, name, category, type |
| `STTM_CUST_ACCOUNT` | CASA | Account details — account class, open date, dormant flag |
| `STTB_ACCOUNT` | CASA | Live account balances (ACY_CLOSING_BAL) |
| `ACVW_ALL_AC_ENTRIES` | Accounting | Transaction view (joins ACTB_DAILY_LOG + ACTB_HISTORY) |
| `ACTB_DAILY_LOG` | Accounting | Today's/recent transactions |
| `ACTB_HISTORY` | Accounting | Historical transactions (>1 month) |
| `ICTB_ENTRIES_HISTORY` | IC Module | Interest & charges history |
| `LNTS_ACCOUNT` | Loans | Loan accounts — status, outstanding balance |
| `STTM_BRANCH` | Core | Branch names for dashboard filtering |

> **Important:** Use a dedicated **READ-ONLY** database user for all queries.
> Ask your FlexCube DBA to create a user with SELECT-only grants on these tables.

---

## ⚙️ Installation

```bash
pip install cx_Oracle pandas scikit-learn xgboost imbalanced-learn joblib matplotlib seaborn
```

Install Oracle Instant Client (required for cx_Oracle):
- Download: https://www.oracle.com/database/technologies/instant-client/downloads.html
- Or use OCMT: https://www.oracle.com/database/technologies/appdev/ocmt.html

---

## 📁 Project Structure

```
flexcube_churn_project/
│
├── 01_extract_flexcube.py        # Extract from FlexCube tables
├── 02_feature_engineering.py     # Banking feature engineering
├── 03_train_model.py             # Train & evaluate model
├── 04_predict_for_powerbi.py     # Score all customers → CSV
├── 05_powerbi_dax_flexcube.py   # DAX + Power BI layout guide
│
├── data/                         # Auto-created
│   └── flexcube_raw_data.csv
│
├── models/                       # Auto-created
│   ├── churn_model.joblib        ← trained model
│   ├── scaler.joblib
│   ├── label_encoders.joblib
│   └── feature_cols.joblib
│
└── outputs/
    ├── flexcube_churn_predictions.csv  ← IMPORT INTO POWER BI
    ├── feature_importance.png
    ├── roc_curve.png
    └── confusion_matrix.png
```

---

## 🚀 Run Order

```bash
# ONE-TIME: Train the model
python 01_extract_flexcube.py       # Pull from FlexCube
python 02_feature_engineering.py    # Engineer features
python 03_train_model.py            # Train model

# RECURRING (daily/weekly): Refresh predictions
python 04_predict_for_powerbi.py    # Score → CSV for Power BI
```

---

## 🔑 Key Churn Signals (FlexCube-Specific)

| Feature | Why It Matters |
|---|---|
| `DAYS_SINCE_LAST_DEBIT` | **#1 signal** — inactivity = early churn indicator |
| `DORMANT_ACCOUNTS` | FlexCube's own dormancy flag — strong churn signal |
| `AC_STAT_DORMANT` | Account-level dormancy from STTM_CUST_ACCOUNT |
| `ZERO_BALANCE_ACCOUNTS` | Customer draining accounts before leaving |
| `ACTIVE_MONTHS` | Engagement breadth — gaps in activity |
| `STICKINESS_SCORE` | Multi-product + loan customers are harder to churn |
| `IS_EARLY_STAGE` | First 12 months = highest churn risk period |
| `CHARGE_TO_BALANCE_RATIO` | High fee burden relative to balance = dissatisfaction |
| `ACTIVE_LOANS` | Loan customers have higher switching costs |

---

## ⚠️ Notes for Your DBA

```sql
-- Create read-only user for the Python scripts
CREATE USER churn_reader IDENTIFIED BY password;
GRANT CONNECT TO churn_reader;
GRANT SELECT ON FCUBS.STTM_CUSTOMER          TO churn_reader;
GRANT SELECT ON FCUBS.STTM_CUST_ACCOUNT      TO churn_reader;
GRANT SELECT ON FCUBS.STTB_ACCOUNT           TO churn_reader;
GRANT SELECT ON FCUBS.ACVW_ALL_AC_ENTRIES    TO churn_reader;
GRANT SELECT ON FCUBS.ACTB_DAILY_LOG         TO churn_reader;
GRANT SELECT ON FCUBS.ACTB_HISTORY           TO churn_reader;
GRANT SELECT ON FCUBS.ICTB_ENTRIES_HISTORY   TO churn_reader;
GRANT SELECT ON FCUBS.LNTS_ACCOUNT           TO churn_reader;
GRANT SELECT ON FCUBS.STTM_BRANCH            TO churn_reader;
```

> Run Script 4 during **off-peak hours** (early morning) to avoid impact on
> FlexCube performance. The correlated subquery in Script 4 is heavy —
> consider asking your DBA to pre-aggregate into a staging table if the
> customer base is large (>500k customers).
