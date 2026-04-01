"""
=============================================================
SCRIPT 5: POWER BI — DAX MEASURES + LAYOUT GUIDE
=============================================================
Purpose : All DAX measures for the FlexCube churn dashboard
          and the recommended visual layout for Power BI
=============================================================
"""

# =============================================================
# DAX MEASURES — Copy each into Power BI as a New Measure
# Table name: flexcube_churn_predictions
# =============================================================

DAX = {

    # ── KPI CARDS ─────────────────────────────────────────

    "Total Active Customers": """
Total Active Customers =
COUNTROWS(flexcube_churn_predictions)
""",

    "High Risk Customers": """
High Risk Customers =
CALCULATE(
    COUNTROWS(flexcube_churn_predictions),
    flexcube_churn_predictions[RISK_TIER] = "High Risk"
)
""",

    "Medium Risk Customers": """
Medium Risk Customers =
CALCULATE(
    COUNTROWS(flexcube_churn_predictions),
    flexcube_churn_predictions[RISK_TIER] = "Medium Risk"
)
""",

    "Churn Risk Rate %": """
Churn Risk Rate % =
DIVIDE(
    CALCULATE(
        COUNTROWS(flexcube_churn_predictions),
        flexcube_churn_predictions[RISK_TIER] IN {"High Risk","Medium Risk"}
    ),
    COUNTROWS(flexcube_churn_predictions)
) * 100
""",

    "Avg Churn Probability": """
Avg Churn Probability =
AVERAGE(flexcube_churn_predictions[CHURN_PROBABILITY])
""",

    "Revenue at Risk": """
Revenue at Risk =
SUMX(
    FILTER(
        flexcube_churn_predictions,
        flexcube_churn_predictions[RISK_TIER] = "High Risk"
    ),
    flexcube_churn_predictions[TOTAL_BALANCE]
        * (flexcube_churn_predictions[CHURN_PROBABILITY] / 100)
)
""",

    "Dormant Account Rate %": """
Dormant Account Rate % =
DIVIDE(
    CALCULATE(
        COUNTROWS(flexcube_churn_predictions),
        flexcube_churn_predictions[IS_LONG_DORMANT] = 1
    ),
    COUNTROWS(flexcube_churn_predictions)
) * 100
""",

    "Total AUM at Risk": """
Total AUM at Risk =
CALCULATE(
    SUM(flexcube_churn_predictions[TOTAL_BALANCE]),
    flexcube_churn_predictions[RISK_TIER] = "High Risk"
)
""",

    # ── CONDITIONAL FORMATTING ────────────────────────────

    "Risk Color Hex": """
Risk Color Hex =
SWITCH(
    SELECTEDVALUE(flexcube_churn_predictions[RISK_TIER]),
    "High Risk",   "#ef4444",
    "Medium Risk", "#f59e0b",
    "Low Risk",    "#10b981",
    "#64748b"
)
""",

    "Churn Prob Band Color": """
Churn Prob Band Color =
VAR prob = SELECTEDVALUE(flexcube_churn_predictions[CHURN_PROBABILITY])
RETURN
    SWITCH(
        TRUE(),
        prob >= 70, "#ef4444",
        prob >= 40, "#f59e0b",
        "#10b981"
    )
""",

    # ── RETENTION ACTION (DAX) ────────────────────────────

    "Retention Action DAX": """
Retention Action DAX =
VAR prob  = SELECTEDVALUE(flexcube_churn_predictions[CHURN_PROBABILITY])
VAR loans = SELECTEDVALUE(flexcube_churn_predictions[ACTIVE_LOANS])
VAR bal   = SELECTEDVALUE(flexcube_churn_predictions[TOTAL_BALANCE])
RETURN
    SWITCH(
        TRUE(),
        prob >= 70 && loans > 0,
            "Loan customer at risk — review loan terms, offer rate reduction",
        prob >= 70 && bal > 10000,
            "High-value customer — assign dedicated RM, offer premium upgrade",
        prob >= 70,
            "Assign account manager — offer fee waiver or product bundle",
        prob >= 40,
            "Send personalized retention offer — loyalty bonus or fee waiver",
        "Healthy — automate check-in, flag for cross-sell opportunity"
    )
""",

    # ── SEGMENT BREAKDOWNS ────────────────────────────────

    "High Risk by Category": """
High Risk by Category =
CALCULATE(
    COUNTROWS(flexcube_churn_predictions),
    flexcube_churn_predictions[RISK_TIER] = "High Risk",
    ALLEXCEPT(
        flexcube_churn_predictions,
        flexcube_churn_predictions[CUSTOMER_CATEGORY]
    )
)
""",

    "Avg Tenure by Risk": """
Avg Tenure by Risk (months) =
AVERAGEX(
    flexcube_churn_predictions,
    flexcube_churn_predictions[TENURE_MONTHS]
)
""",

    # ── LOAN-LINKED CUSTOMERS ─────────────────────────────

    "High Risk With Active Loan": """
High Risk With Active Loan =
CALCULATE(
    COUNTROWS(flexcube_churn_predictions),
    flexcube_churn_predictions[RISK_TIER] = "High Risk",
    flexcube_churn_predictions[ACTIVE_LOANS] > 0
)
""",

    # ── STICKINESS ────────────────────────────────────────

    "Avg Stickiness Score": """
Avg Stickiness Score =
AVERAGE(flexcube_churn_predictions[STICKINESS_SCORE])
""",

    # ── ROW LEVEL SECURITY (for Branch Managers) ──────────

    "RLS Branch Filter": """
-- Paste this as a Row-Level Security FILTER rule
-- on table: flexcube_churn_predictions
-- So branch managers only see their own branch

[PRIMARY_BRANCH] = LOOKUPVALUE(
    BranchUsers[BRANCH_CODE],
    BranchUsers[USERNAME],
    USERPRINCIPALNAME()
)
"""
}

print("═" * 65)
print("  FLEXCUBE CHURN DASHBOARD — DAX MEASURES")
print("  Table name: flexcube_churn_predictions")
print("═" * 65)
for name, formula in DAX.items():
    print(f"\n{'─'*65}")
    print(f"  Measure: {name}")
    print(f"{'─'*65}")
    print(formula.strip())


# =============================================================
# POWER BI DASHBOARD LAYOUT
# =============================================================
LAYOUT = """
═══════════════════════════════════════════════════════════════
  POWER BI DASHBOARD LAYOUT — FLEXCUBE CHURN DASHBOARD
═══════════════════════════════════════════════════════════════

PAGE 1 ── EXECUTIVE OVERVIEW
───────────────────────────────────────────────────────────────
SLICERS (top bar):
  [CUSTOMER_CATEGORY]  [RISK_TIER]  [BRANCH_NAME]  [Date]

ROW 1 — KPI Cards (6 cards):
  [Total Active Customers]  [High Risk Customers]
  [Churn Risk Rate %]       [Revenue at Risk]
  [Total AUM at Risk]       [Dormant Account Rate %]

ROW 2:
  LEFT (40%): Donut Chart
    → Risk Tier Distribution (RISK_TIER count)
    → Color: Red=High, Amber=Medium, Green=Low

  RIGHT (60%): Bar Chart
    → Avg Churn Probability by CUSTOMER_CATEGORY
    → (RETAIL vs SME vs CORP vs etc.)

ROW 3:
  Clustered Bar Chart
  → Count of customers per BRANCH_NAME, split by RISK_TIER
  → Sort by High Risk count descending

───────────────────────────────────────────────────────────────
PAGE 2 ── AT-RISK CUSTOMER LIST
───────────────────────────────────────────────────────────────
SLICERS:
  [RISK_TIER]  [CUSTOMER_CATEGORY]  [BRANCH_NAME]  [ACTIVE_LOANS > 0]

TABLE VISUAL (sortable):
  CIF_ID | CUSTOMER_NAME | CUSTOMER_CATEGORY | TENURE_MONTHS
  TOTAL_BALANCE | CHURN_PROBABILITY (with data bar + color)
  DAYS_SINCE_LAST_DEBIT | ACTIVE_LOANS | RISK_TIER
  RETENTION_ACTION

  → Conditional format CHURN_PROBABILITY:
    ≥70 = Red background  |  40–69 = Amber  |  <40 = Green
  → Sort default: CHURN_PROBABILITY DESC

EXPORT BUTTON:
  → Add "Export to Excel" button so Relationship Managers
    can download their at-risk list weekly

───────────────────────────────────────────────────────────────
PAGE 3 ── CHURN DRIVERS & INSIGHTS
───────────────────────────────────────────────────────────────
ROW 1:
  LEFT: Scatter Plot
    TENURE_MONTHS (X) vs CHURN_PROBABILITY (Y)
    Bubble size = TOTAL_BALANCE
    Color = RISK_TIER
    → Shows: new + low-balance customers are highest risk

  RIGHT: Bar Chart
    Avg DAYS_SINCE_LAST_DEBIT by RISK_TIER
    → Clear inactivity gap between risk segments

ROW 2:
  LEFT: Stacked Bar
    TOTAL_LOANS count by RISK_TIER
    → Loan customers should show lower churn

  RIGHT: Image visual
    → Import outputs/feature_importance.png
    → Shows which FlexCube fields drive churn

ROW 3:
  Table: Product Mix by Risk
  RISK_TIER | Avg SAVINGS_ACCOUNTS | Avg CURRENT_ACCOUNTS
            | Avg TOTAL_LOANS | Avg STICKINESS_SCORE

───────────────────────────────────────────────────────────────
PAGE 4 ── BRANCH PERFORMANCE
───────────────────────────────────────────────────────────────
  Map or Bar: High Risk count by BRANCH_NAME
  Table: Branch | Total Customers | High Risk | Risk Rate % | AUM at Risk
  (Enable Row-Level Security so each branch manager
   only sees their own branch data)

───────────────────────────────────────────────────────────────
TIPS & CONFIGURATION
───────────────────────────────────────────────────────────────
Data refresh:
  → Import outputs/flexcube_churn_predictions.csv
  → Get Data → Text/CSV → Load
  → Schedule: run Script 4 daily → Power BI Gateway refresh

Conditional formatting on CHURN_PROBABILITY:
  → Field value → Measure: Churn Prob Band Color

Row Level Security for branch managers:
  → Modeling → Manage Roles → use RLS Branch Filter measure

Recommended: Add a DateTable and SCORED_AT relationship
  → Enables "trend over time" line chart of churn rate
═══════════════════════════════════════════════════════════════
"""

print("\n\n" + LAYOUT)
