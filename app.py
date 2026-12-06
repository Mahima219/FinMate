"""
FinMate — AI Personal Financial Chief of Staff
Complete: Dashboard + SQLite + AI Receipt Scanner (Tesseract.js) + Voice Input + Affordability Simulator + Spending Breakdown + Transaction Details + AI Model Selector
+ n8n Automation Agents (budget, expense analysis, reminders, monthly report)
+ User Profile (stored privately in the browser) + Logout & Reset Demo.

Run:  python app.py  →  open http://127.0.0.1:5000
"""

import base64
import calendar
import hashlib
import hmac
import json
import os
import random
import re
import socket
import sqlite3
import statistics
import threading
import time
import traceback
import urllib.error
import urllib.request
import uuid
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from functools import wraps
from pathlib import Path
from urllib.parse import urlparse

from dotenv import load_dotenv
from flask import Flask, redirect, render_template, request, url_for

# Load .env BEFORE we try to use GEMINI_API_KEY
load_dotenv()

try:
    from google import genai
    from google.genai import types
except ImportError:
    genai = None
    types = None

# --------------------------------------------------------------------------
# Setup
# --------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent          # project folder
DB_PATH = BASE_DIR / "finmate.db"                   # database lives next to app.py

app = Flask(__name__)

# Allowed Gemini models for the selector
ALLOWED_MODELS = {
    "gemini-3.5-flash": "Gemini 3.5 Flash",
    "gemini-3.5-flash-lite": "Gemini 3.5 Flash-Lite",
    "gemini-3.5-pro": "Gemini 3.5 Pro",
}
DEFAULT_MODEL = "gemini-3.5-flash"

# Categories shown in the "Add Expense" dropdown.
# Order: expenses first, then Income
CATEGORIES = [
    "Food", "Entertainment", "Health", "Transport", "Bills", "Shopping", "Miscellaneous", "Income"
]

# Icon + badge styling per category (Tailwind classes, used by the dashboard).
CATEGORY_STYLES = {
    "Food":           {"icon": "utensils",      "bg": "bg-orange-500/10",   "ring": "ring-orange-500/25",   "text": "text-orange-400",   "badge": "bg-orange-500/10 text-orange-300",  "chart": "#fb923c"},
    "Entertainment":  {"icon": "clapperboard",  "bg": "bg-purple-500/10",   "ring": "ring-purple-500/25",   "text": "text-purple-400",   "badge": "bg-purple-500/10 text-purple-300",  "chart": "#a855f7"},
    "Health":         {"icon": "heart-pulse",   "bg": "bg-rose-500/10",     "ring": "ring-rose-500/25",     "text": "text-rose-400",     "badge": "bg-rose-500/10 text-rose-300",    "chart": "#f43f5e"},
    "Transport":      {"icon": "bus",           "bg": "bg-cyan-500/10",     "ring": "ring-cyan-500/25",     "text": "text-cyan-400",     "badge": "bg-cyan-500/10 text-cyan-300",    "chart": "#06b6d4"},
    "Bills":          {"icon": "receipt",       "bg": "bg-sky-500/10",      "ring": "ring-sky-500/25",      "text": "text-sky-400",      "badge": "bg-sky-500/10 text-sky-300",      "chart": "#0ea5e9"},
    "Shopping":       {"icon": "shopping-bag",  "bg": "bg-pink-500/10",     "ring": "ring-pink-500/25",     "text": "text-pink-400",     "badge": "bg-pink-500/10 text-pink-300",    "chart": "#ec4899"},
    "Miscellaneous":  {"icon": "more-horizontal","bg": "bg-zinc-500/10",     "ring": "ring-zinc-500/25",     "text": "text-zinc-400",     "badge": "bg-zinc-500/10 text-zinc-300",    "chart": "#71717a"},
    "Income":         {"icon": "banknote",      "bg": "bg-emerald-500/10",  "ring": "ring-emerald-500/25",  "text": "text-emerald-400",  "badge": "bg-emerald-500/10 text-emerald-300", "chart": "#22c55e"},
}

# Placeholder AI suggestions — replaced by the real agent in Phase 4.
ACTION_QUEUE = [
    {
        "title": "netflix-cancel",
        "icon": "tv",
        "tag": "Subscription audit",
        "text": "Netflix ₹649 unused for 45 days — cancel subscription?",
        "impact": "Saves ₹7,788 / year if cancelled.",
    },
    {
        "title": "swiggy-refund",
        "icon": "package-search",
        "tag": "Refund chase",
        "text": "Swiggy Order #402 delayed — chase ₹350 refund?",
        "impact": "Agent will email Swiggy support and track the reply.",
    },
]

# Realistic UPI payment methods for Indian context
PAYMENT_METHODS = ["UPI", "Debit Card", "Credit Card", "Net Banking", "Auto-Debit", "Wallet", "Cash"]

# Category keywords for smart OCR parsing
CATEGORY_KEYWORDS = {
    "Food": ["swiggy", "zomato", "restaurant", "cafe", "food", "dinner", "lunch", "breakfast", "pizza", "burger", "biryani", "mess", "canteen", "hotel", "dhaba", "tiffin", "catering"],
    "Entertainment": ["netflix", "spotify", "prime", "hotstar", "sony liv", "zee5", "movie", "cinema", "pvr", "inox", "bookmyshow", "concert", "event", "gaming", "steam", "playstation", "xbox"],
    "Health": ["pharmacy", "medical", "hospital", "clinic", "doctor", "lab", "diagnostic", "apollo", "medplus", "1mg", "pharmeasy", "medicine", "drug", "vitamin", "health", "dental", "physio", "pathology"],
    "Transport": ["uber", "ola", "rapido", "metro", "bus", "train", "irctc", "railway", "petrol", "diesel", "fuel", "cng", "ev charging", "parking", "toll", "auto", "rickshaw", "cab", "taxi"],
    "Bills": ["electricity", "water", "gas", "broadband", "wifi", "internet", "jio", "airtel", "bsnl", "act", "hathway", "recharge", "bill", "mobile", "postpaid", "prepaid", "dth", "tata sky", "dish tv"],
    "Shopping": ["amazon", "flipkart", "myntra", "ajio", "meesho", "nykaa", "shopping", "mall", "store", "purchase", "order", "clothing", "electronics", "fashion", "footwear", "accessories"],
    "Miscellaneous": ["stationery", "grocery", "supermarket", "big bazaar", "d-mart", "reliance fresh", "more", "spencer", "general", "misc", "other", "donation", "charity", "gift", "salary", "cashback"],
}

# --------------------------------------------------------------------------
# Database helpers
# --------------------------------------------------------------------------

def get_db():
    """Open a connection with dictionary-style rows (row["title"] instead of row[0])."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def seed_sample_transactions(conn) -> None:
    """Insert the original 12 sample transactions (dates are relative to today)."""
    today = date.today()
    days_ago = lambda d: (today - timedelta(days=d)).isoformat()

    def random_time():
        h = random.randint(7, 23)
        m = random.randint(0, 59)
        return f"{h:02d}:{m:02d}"

    def random_utr():
        return "".join(str(random.randint(0, 9)) for _ in range(12))

    def random_pm():
        return random.choice(PAYMENT_METHODS)

    seed = [
        # (title, amount, type, category, days_ago)
        ("Swiggy Order — Biryani",        450.0,   "expense", "Food",           1),
        ("Netflix Subscription",          649.0,   "expense", "Entertainment",  4),
        ("JioFiber Broadband",            999.0,   "expense", "Bills",          7),
        ("Electricity Bill (MSEB)",       1850.0,  "expense", "Bills",          11),
        ("Freelance Income — Web Design", 15000.0, "income",  "Income",         14),
        ("Metro Card Recharge",           120.0,   "expense", "Transport",      17),
        ("Amazon — Wireless Earbuds",     1299.0,  "expense", "Shopping",       20),
        ("Apollo Pharmacy",               540.0,   "expense", "Health",         24),
        ("Salary — November",             48000.0, "income",  "Income",         27),
        ("Auto Ride — Ola",               90.0,    "expense", "Transport",      32),
        # New seed entries for Health and Miscellaneous
        ("Dolo 650 + Vitamin D3",         180.0,   "expense", "Health",         3),
        ("Stationery — Pen & Notebook",   120.0,   "expense", "Miscellaneous",  5),
    ]

    for (t, a, ty, c, d) in seed:
        tx_date = days_ago(d)
        tx_time = random_time()
        tx_utr = random_utr()
        tx_pm = random_pm() if ty == "expense" else "Salary Credit"
        conn.execute(
            "INSERT INTO transactions (title, amount, type, category, date, time, utr, payment_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (t, a, ty, c, tx_date, tx_time, tx_utr, tx_pm),
        )


def init_db():
    """Create tables, run migrations, and seed dummy data — only the very first time."""
    conn = get_db()

    # Create base table
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS transactions (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            title    TEXT    NOT NULL,
            amount   REAL    NOT NULL,
            type     TEXT    NOT NULL CHECK (type IN ('income', 'expense')),
            category TEXT    NOT NULL,
            date     TEXT    NOT NULL,
            time     TEXT,
            utr      TEXT,
            payment_method TEXT
        )
        """
    )

    # ---- Migration: add missing columns if they don't exist ----
    cursor = conn.execute("PRAGMA table_info(transactions)")
    existing_cols = {row[1] for row in cursor.fetchall()}

    if "time" not in existing_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN time TEXT")
    if "utr" not in existing_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN utr TEXT")
    if "payment_method" not in existing_cols:
        conn.execute("ALTER TABLE transactions ADD COLUMN payment_method TEXT")

    # Seed only if the table is empty.
    if conn.execute("SELECT COUNT(*) FROM transactions").fetchone()[0] == 0:
        seed_sample_transactions(conn)

    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Queries + calculations
# --------------------------------------------------------------------------

def get_all_transactions():
    """Newest transactions first."""
    conn = get_db()
    rows = conn.execute(
        "SELECT * FROM transactions ORDER BY date DESC, time DESC, id DESC"
    ).fetchall()
    conn.close()
    return rows


def get_kpis():
    """
    Total Balance = all-time income − all-time expenses
    Monthly Spend = expenses dated in the current calendar month
    Net Savings   = all-time income − all-time expenses
    """
    rows = get_all_transactions()
    this_month = date.today().strftime("%Y-%m")   # e.g. "2026-12"

    total_income = sum(r["amount"] for r in rows if r["type"] == "income")
    total_expense = sum(r["amount"] for r in rows if r["type"] == "expense")
    monthly_spend = sum(
        r["amount"]
        for r in rows
        if r["type"] == "expense" and r["date"].startswith(this_month)
    )
    return {
        "balance": total_income - total_expense,
        "monthly_spend": monthly_spend,
        "net_savings": total_income - total_expense,
    }


def get_spending_breakdown():
    """
    Returns dict: category -> {"amount": float, "percentage": float}
    Includes ALL expense transactions from the database (not just current month).
    """
    rows = get_all_transactions()

    # Aggregate by category for ALL expenses
    cat_totals = {}
    for r in rows:
        if r["type"] == "expense":
            cat = r["category"]
            cat_totals[cat] = cat_totals.get(cat, 0) + r["amount"]

    total = sum(cat_totals.values())
    if total == 0:
        return {}

    breakdown = {}
    for cat, amt in sorted(cat_totals.items(), key=lambda x: -x[1]):
        breakdown[cat] = {
            "amount": amt,
            "percentage": round((amt / total) * 100, 1)
        }
    return breakdown


def get_financial_summary():
    """Get comprehensive financial data for the affordability simulator."""
    rows = get_all_transactions()
    this_month = date.today().strftime("%Y-%m")

    total_income = sum(r["amount"] for r in rows if r["type"] == "income")
    total_expense = sum(r["amount"] for r in rows if r["type"] == "expense")
    monthly_income = sum(r["amount"] for r in rows if r["type"] == "income" and r["date"].startswith(this_month))
    monthly_expense = sum(r["amount"] for r in rows if r["type"] == "expense" and r["date"].startswith(this_month))

    # Top spending categories (all time)
    cat_totals = {}
    for r in rows:
        if r["type"] == "expense":
            cat = r["category"]
            cat_totals[cat] = cat_totals.get(cat, 0) + r["amount"]
    top_categories = sorted(cat_totals.items(), key=lambda x: -x[1])[:5]

    return {
        "total_balance": total_income - total_expense,
        "total_income": total_income,
        "total_expense": total_expense,
        "monthly_income": monthly_income,
        "monthly_expense": monthly_expense,
        "monthly_surplus": monthly_income - monthly_expense,
        "top_categories": [{"category": c, "amount": a} for c, a in top_categories],
    }


def save_transaction(title, amount, tx_type, category, tx_date, tx_time=None, tx_utr=None, tx_pm=None):
    """Save a transaction and return its new id."""
    live_entry = tx_time is None          # created just now by the user (not an imported/seeded row)
    if tx_time is None:
        tx_time = datetime.now().strftime("%H:%M")
    if tx_utr is None:
        tx_utr = "".join(str(random.randint(0, 9)) for _ in range(12))
    if tx_pm is None:
        tx_pm = random.choice(PAYMENT_METHODS) if tx_type == "expense" else "Salary Credit"

    conn = get_db()

    # Duplicate guard (agent upgrade): an identical live entry in the same minute is a
    # double-click / double-submit, so return the existing row instead of inserting again.
    if live_entry:
        dup = conn.execute(
            "SELECT id FROM transactions WHERE title = ? AND amount = ? AND type = ? "
            "AND category = ? AND date = ? AND time = ? LIMIT 1",
            (title, amount, tx_type, category, tx_date, tx_time),
        ).fetchone()
        if dup:
            conn.close()
            return dup["id"]

    cur = conn.execute(
        "INSERT INTO transactions (title, amount, type, category, date, time, utr, payment_method) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (title, amount, tx_type, category, tx_date, tx_time, tx_utr, tx_pm),
    )
    conn.commit()
    new_id = cur.lastrowid
    conn.close()

    # Smart Budget Monitoring Agent: re-check the budget in the background after every expense.
    if tx_type == "expense":
        _trigger_budget_check()
    return new_id


# --------------------------------------------------------------------------
# Template filters
# --------------------------------------------------------------------------

@app.template_filter("inr")
def inr(value):
    """Format a number as Indian Rupees, e.g. 15000 → ₹15,000."""
    return "₹" + format(int(round(value)), ",d")


@app.template_filter("time12")
def time12(value):
    """Convert HH:MM to 12-hour format (e.g., 20:42 → 08:42 PM)."""
    if not value:
        return ""
    try:
        h, m = map(int, value.split(":")[:2])
        suffix = "AM" if h < 12 else "PM"
        h12 = h % 12
        if h12 == 0:
            h12 = 12
        return f"{h12:02d}:{m:02d} {suffix}"
    except (ValueError, AttributeError):
        return value


# --------------------------------------------------------------------------
# AI Helpers (Gemini)
# --------------------------------------------------------------------------

_GEMINI_LAST_ERROR = None   # short, key-free reason for the most recent Gemini failure


def get_gemini_client():
    """Create and return a Gemini client, or None if SDK/key missing."""
    if genai is None:
        return None
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "your_api_key_here":
        return None
    return genai.Client(api_key=api_key)


def call_gemini(prompt: str, model_name: str = DEFAULT_MODEL) -> str | None:
    """
    Call Gemini with the given prompt and model.
    Returns the raw text response or None on failure.
    """
    client = get_gemini_client()
    if client is None:
        return None

    # Validate model
    if model_name not in ALLOWED_MODELS:
        model_name = DEFAULT_MODEL

    # Try the selected model first; if it fails (bad model id, quota, outage) retry once
    # with the default model so the agents still answer with Gemini.
    global _GEMINI_LAST_ERROR
    tried = [model_name] + ([DEFAULT_MODEL] if model_name != DEFAULT_MODEL else [])
    for name in tried:
        try:
            response = client.models.generate_content(
                model=name,
                contents=prompt,
            )
            text = response.text.strip()
            # Strip markdown code fences if present
            if text.startswith("```"):
                text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.DOTALL)
            _GEMINI_LAST_ERROR = None
            return text
        except Exception as e:
            # Keep a short, key-free reason so the UI can explain what went wrong.
            reason = re.sub(r"AIza[0-9A-Za-z_\-]{20,}", "[hidden]", str(e))
            _GEMINI_LAST_ERROR = re.sub(r"\s+", " ", reason).strip()[:180]
            app.logger.error(f"Gemini call failed (model={name}): {_GEMINI_LAST_ERROR}")
    return None


def parse_voice_with_gemini(transcript: str, model_name: str = DEFAULT_MODEL) -> dict | None:
    """
    Send natural language text to Gemini and ask for strict JSON transaction extraction.
    """
    categories_list = ", ".join([c for c in CATEGORIES if c != "Income"])

    prompt = (
        "You are an Indian expense tracker. Parse this voice transcript into a transaction.\n"
        "Return ONLY strict JSON — no markdown, no commentary:\n"
        "{\n"
        '  "title": "Brief description (e.g., Zomato dinner, Petrol)",\n'
        '  "amount": 200,\n'
        '  "category": "Food|Entertainment|Health|Transport|Bills|Shopping|Miscellaneous",\n'
        '  "type": "expense|income",\n'
        '  "date": "YYYY-MM-DD"\n'
        "}\n\n"
        "Rules:\n"
        "- Transcript may be Hindi+English mixed (Hinglish). Handle both.\n"
        "- If date is missing or relative (e.g., 'yesterday', 'today'), use today's date.\n"
        "- Amount must be a number (no commas, no currency symbol).\n"
        f"- Category must be exactly one of: {categories_list}\n"
        "- Use 'Miscellaneous' for small/random/unclear expenses.\n"
        "- Use 'Health' for pharmacy, medical, hospital, clinic, lab, diagnostic expenses.\n"
        "- Type is 'expense' for spending, 'income' for earnings.\n"
        f"- Today is {date.today().isoformat()}.\n"
        f"- Transcript: \"{transcript}\""
    )

    text = call_gemini(prompt, model_name)
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        app.logger.warning(f"Gemini voice JSON parse failed: {e}, text: {text[:200]}")
        return None


def simulate_affordability(purchase_name: str, cost: float, purchase_type: str, model_name: str = DEFAULT_MODEL) -> dict:
    """
    Analyze affordability with the user's real financial data.
    Returns a dict with verdict, balance_after, impact_summary, actionable_tips and
    engine ("gemini" or "math").

    The verdict and balance_after are always computed by the math rules below
    (Python does the arithmetic). Gemini only writes the human-readable text. If Gemini
    is unavailable, errors, or returns invalid JSON, the pure-math result is returned.
    """
    summary = get_financial_summary()
    total_balance = float(summary["total_balance"])
    monthly_surplus = float(summary["monthly_surplus"])
    monthly_income = float(summary["monthly_income"])
    monthly_expense = float(summary["monthly_expense"])
    top_cats = summary.get("top_categories", []) or []

    is_emi = purchase_type in ("emi", "monthly", "recurring")
    monthly_emi = (cost / 12) if is_emi else 0.0
    balance_after = total_balance - cost

    # --- Single source of truth for the verdict ---
    def compute_verdict() -> str:
        if is_emi:
            # 12-month tenure assumed
            if total_balance <= 0 or cost > total_balance * 0.60:
                return "Don't Buy Yet"
            if cost <= total_balance * 0.20 and (monthly_surplus >= monthly_emi or total_balance >= cost * 4):
                return "Safe to Buy"
            return "Tight Budget"
        # One-time purchase (monthly_surplus is intentionally NOT a blocker:
        # this month's income may simply not be logged yet)
        if total_balance <= 0 or cost > total_balance * 0.40:
            return "Don't Buy Yet"
        if cost <= total_balance * 0.15:
            return "Safe to Buy"
        return "Tight Budget"

    verdict = compute_verdict()

    def build_impact() -> str:
        if is_emi:
            return (
                f"EMI of ₹{monthly_emi:,.0f}/month for 12 months (total ₹{cost:,.0f}). "
                f"Balance after the full amount: ₹{balance_after:,.0f} from ₹{total_balance:,.0f}."
            )
        return (
            f"One-time cost of ₹{cost:,.0f}. "
            f"Remaining balance would be ₹{balance_after:,.0f} (from ₹{total_balance:,.0f})."
        )

    def build_tips() -> list:
        tips = []
        if top_cats:
            tips.append(
                f"Your top expense is {top_cats[0]['category']} (₹{top_cats[0]['amount']:,.0f}). "
                "Trimming it a little is the quickest way to make room for this."
            )
        if balance_after >= 0:
            tips.append(f"After this purchase you'd have ₹{balance_after:,.0f} left. Keep a cushion for essentials before spending more.")
        else:
            tips.append(f"This would take your balance to -₹{abs(balance_after):,.0f}. Save up or add income before buying.")
        if len(top_cats) > 1:
            tips.append(f"{top_cats[1]['category']} is your next biggest spend (₹{top_cats[1]['amount']:,.0f}). Look for easy savings there too.")
        elif monthly_surplus > 0:
            tips.append(f"This month's surplus is ₹{monthly_surplus:,.0f}. Set part of it aside for this purchase.")
        else:
            tips.append(f"This month: ₹{monthly_income:,.0f} income vs ₹{monthly_expense:,.0f} expenses. Log all income so the picture stays accurate.")
        while len(tips) < 3:
            tips.append("Track every expense for a week to spot small leaks.")
        return tips[:3]

    def math_result() -> dict:
        return {
            "verdict": verdict,
            "balance_after": round(balance_after, 2),
            "impact_summary": build_impact(),
            "actionable_tips": build_tips(),
            "engine": "math",
        }

    # --- Try Gemini (text only); any failure -> math fallback ---
    try:
        cats_text = ", ".join(f"{c['category']} ₹{c['amount']:,.0f}" for c in top_cats) or "none yet"
        prompt = "\n".join([
            "You are a careful Indian personal-finance advisor. Explain a purchase's affordability to the user.",
            "Return ONLY strict JSON — no markdown, no commentary:",
            "{",
            '  "verdict": "Safe to Buy|Tight Budget|Don\'t Buy Yet",',
            '  "balance_after": <number>,',
            '  "impact_summary": "1-2 short sentences with accurate ₹ numbers",',
            '  "actionable_tips": ["Tip 1", "Tip 2", "Tip 3"]',
            "}",
            "",
            "User's Financial Snapshot:",
            f"- Total Balance: ₹{total_balance:,.0f}",
            f"- Total Income (all-time): ₹{summary['total_income']:,.0f}",
            f"- Total Expenses (all-time): ₹{summary['total_expense']:,.0f}",
            f"- This Month's Income: ₹{monthly_income:,.0f}",
            f"- This Month's Expenses: ₹{monthly_expense:,.0f}",
            f"- This Month's Surplus: ₹{monthly_surplus:,.0f}",
            f"- Top Spending Categories: {cats_text}",
            "",
            f"Proposed Purchase: {purchase_name}",
            f"Cost: ₹{cost:,.0f}",
            f"Type: {purchase_type}",
            "",
            "Rules (already applied; your verdict MUST match the pre-computed one):",
            f"- Pre-computed verdict: {verdict}",
            f"- Pre-computed balance_after: {balance_after:.2f}",
            "- One-time: 'Don't Buy Yet' if total balance <= 0 or cost > 40% of total balance; "
            "'Safe to Buy' if cost <= 15%; otherwise 'Tight Budget'.",
            "- EMI/recurring (12-month tenure, monthly EMI = cost/12): 'Don't Buy Yet' if total balance <= 0 or cost > 60% of total balance; "
            "'Safe to Buy' if cost <= 20% of total balance AND (monthly surplus >= monthly EMI OR total balance >= 4x cost); otherwise 'Tight Budget'.",
            "- Do NOT treat a negative or zero monthly surplus as a blocker for one-time purchases "
            "(this month's income may not be logged yet).",
            "- balance_after = total balance - cost.",
            "- impact_summary must use accurate ₹ numbers from above and must agree with the verdict.",
            "- Exactly 3 tips, each practical and referencing their real top categories and/or remaining balance.",
        ])
        text = call_gemini(prompt, model_name)
        if text:
            d = json.loads(text)
            if isinstance(d, dict):
                impact = " ".join(str(d.get("impact_summary", "")).split())[:400]
                raw_tips = d.get("actionable_tips")
                tips = [" ".join(str(t).split())[:300] for t in raw_tips if str(t).strip()] if isinstance(raw_tips, list) else []
                if impact and len(tips) >= 3:
                    return {
                        "verdict": verdict,                       # math is the authority
                        "balance_after": round(balance_after, 2),
                        "impact_summary": impact,
                        "actionable_tips": tips[:3],
                        "engine": "gemini",
                    }
            app.logger.warning(f"Gemini affordability JSON invalid/incomplete: {text[:200]}")
    except Exception as e:  # invalid JSON, network error, anything unexpected
        app.logger.warning(f"Gemini affordability failed, using math fallback: {e}")

    return math_result()


def validate_and_normalize_tx(data: dict, default_date: str) -> dict | None:
    """Validate and normalize a transaction dict from AI. Returns None if invalid."""
    if not isinstance(data, dict):
        return None

    title = str(data.get("title", "")).strip()
    amount = data.get("amount")
    category = str(data.get("category", "")).strip()
    tx_type = str(data.get("type", "")).strip().lower()
    tx_date = str(data.get("date", "")).strip()

    if not title:
        return None
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return None
    if amount <= 0:
        return None
    if category not in CATEGORIES:
        return None
    if tx_type not in ("income", "expense"):
        return None
    # Validate date format YYYY-MM-DD
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", tx_date):
        tx_date = default_date

    return {
        "title": title,
        "amount": amount,
        "category": category,
        "type": tx_type,
        "date": tx_date,
    }


# --------------------------------------------------------------------------
# Routes
# --------------------------------------------------------------------------

@app.route("/")
def dashboard():
    return render_template(
        "index.html",
        transactions=get_all_transactions(),
        kpis=get_kpis(),
        categories=CATEGORIES,
        category_colors=CATEGORY_STYLES,
        action_queue=ACTION_QUEUE,
        spending_breakdown=get_spending_breakdown(),
        allowed_models=ALLOWED_MODELS,
        default_model=DEFAULT_MODEL,
    )


@app.route("/add", methods=["POST"])
def add_transaction():
    """Save a new transaction from the Add Expense modal, then refresh the dashboard."""
    title = request.form.get("title", "").strip()
    amount = request.form.get("amount", type=float)
    tx_type = request.form.get("type", "expense")
    category = request.form.get("category", "Food")
    tx_date = request.form.get("date") or date.today().isoformat()

    saved = False
    if title and amount is not None and amount > 0 and tx_type in ("income", "expense"):
        save_transaction(title, amount, tx_type, category, tx_date)
        saved = True

    if saved:
        return redirect(url_for("dashboard", added=1))
    return redirect(url_for("dashboard"))


# ---- OCR Receipt Scanner (client-side Tesseract.js + smart parser, server just saves) ----
@app.route("/api/add-expense", methods=["POST"])
def api_add_expense():
    """
    Receive pre-parsed transaction data from client-side OCR + smart parser,
    validate, save to DB. Works for both OCR and voice fallbacks.
    """
    data = request.get_json(silent=True) or {}
    title = str(data.get("title", "")).strip()
    amount = data.get("amount")
    category = str(data.get("category", "")).strip()
    tx_type = str(data.get("type", "expense")).strip().lower()
    tx_date = str(data.get("date", "")).strip()

    # Validation
    if not title:
        return {"ok": False, "error": "Missing merchant/title"}, 400
    try:
        amount = float(amount)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Invalid amount"}, 400
    if amount <= 0:
        return {"ok": False, "error": "Amount must be positive"}, 400
    if category not in CATEGORIES:
        return {"ok": False, "error": f"Invalid category. Must be one of: {', '.join(CATEGORIES)}"}, 400
    if tx_type not in ("income", "expense"):
        return {"ok": False, "error": "Type must be 'expense' or 'income'"}, 400
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", tx_date):
        tx_date = date.today().isoformat()

    save_transaction(title, amount, tx_type, category, tx_date)
    return {
        "ok": True,
        "message": f"Added {title} ₹{amount:,.0f}",
        "transaction": {"title": title, "amount": amount, "category": category, "type": tx_type, "date": tx_date},
    }


# ---- Voice Input ----
@app.route("/api/voice-expense", methods=["POST"])
def api_voice_expense():
    """Receive transcript text, extract transaction via Gemini (with regex fallback), save to DB."""
    data = request.get_json(silent=True) or {}
    transcript = str(data.get("transcript", "")).strip()
    model_name = str(data.get("model", DEFAULT_MODEL)).strip()

    if not transcript:
        return {"ok": False, "error": "Empty transcript"}, 400

    today = date.today().isoformat()

    # Try Gemini first
    extracted = parse_voice_with_gemini(transcript, model_name)

    # Regex fallback if Gemini fails
    if not extracted:
        extracted = parse_voice_with_regex(transcript, today)

    if not extracted:
        return {"ok": False, "error": "AI could not understand. Try again or use the text fallback."}, 400

    tx = validate_and_normalize_tx(extracted, today)
    if not tx:
        return {"ok": False, "error": "AI returned invalid data. Please enter manually."}, 400

    # (was save_transaction(**tx), which crashed: the dict uses "type"/"date" but the function expects tx_type/tx_date)
    save_transaction(tx["title"], tx["amount"], tx["type"], tx["category"], tx["date"])
    return {
        "ok": True,
        "message": f"Added {tx['title']} ₹{tx['amount']:,.0f}",
        "transaction": tx,
        "model_used": model_name,
    }


def parse_voice_with_regex(transcript: str, default_date: str) -> dict | None:
    """Regex-based fallback parser for voice transcripts (Hindi/English)."""
    t = transcript.lower()

    # Extract amount - look for numbers followed by rupees/rs/₹
    amount_patterns = [
        r'(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:rupees?|rupay(?:e|a)?|rupaiye?|rs\.?|₹|रुपये|रुपए|रुपया)',
        r'(?:₹|rs\.?)\s*(\d+(?:,\d{3})*(?:\.\d+)?)',
        r'(?:spent|paid|cost|kharch)\s*(\d+(?:,\d{3})*(?:\.\d+)?)',
        r'(\d+(?:,\d{3})*(?:\.\d+)?)\s*(?:on|pe|par)',
    ]
    amount = None
    for pattern in amount_patterns:
        m = re.search(pattern, t)
        if m:
            try:
                amount = float(m.group(1).replace(',', ''))
                break
            except ValueError:
                continue

    if amount is None:
        return None

    # Determine category from keywords
    category = "Miscellaneous"
    for cat, keywords in CATEGORY_KEYWORDS.items():
        for kw in keywords:
            if kw.lower() in t:
                category = cat
                break
        if category != "Miscellaneous":
            break

    # Determine type (income vs expense)
    income_keywords = ["salary", "income", "received", "credit", "earned", "milna", "aaya", "mile"]
    tx_type = "expense"
    for kw in income_keywords:
        if kw in t:
            tx_type = "income"
            break

    # Extract title - use first meaningful phrase
    title = transcript.strip()[:80]

    return {
        "title": title,
        "amount": amount,
        "category": category,
        "type": tx_type,
        "date": default_date,
    }


# ---- Dashboard Upgrade: Spending Breakdown API ----
@app.route("/api/spending-breakdown")
def api_spending_breakdown():
    """Return spending breakdown by category for Chart.js (ALL expenses)."""
    breakdown = get_spending_breakdown()
    # Ensure consistent category order for chart
    categories_order = [c for c in CATEGORIES if c != "Income"]
    labels = []
    data = []
    colors = []
    for cat in categories_order:
        if cat in breakdown:
            labels.append(cat)
            data.append(breakdown[cat]["amount"])
            colors.append(CATEGORY_STYLES[cat]["chart"])
    return {
        "labels": labels,
        "data": data,
        "colors": colors,
    }


# ---- Phase 3: Affordability Simulator ----
@app.route("/api/simulate-affordability", methods=["POST"])
def api_simulate_affordability():
    """Analyze if user can afford a purchase based on their financial data."""
    data = request.get_json(silent=True) or {}
    purchase_name = str(data.get("item", "")).strip() or str(data.get("purchase_name", "")).strip()
    cost = data.get("cost")
    purchase_type = str(data.get("purchase_type", "one-time")).strip().lower()
    model_name = str(data.get("model", DEFAULT_MODEL)).strip()

    if not purchase_name:
        return {"ok": False, "error": "Purchase name is required"}, 400
    try:
        cost = float(cost)
    except (TypeError, ValueError):
        return {"ok": False, "error": "Invalid cost"}, 400
    if cost <= 0:
        return {"ok": False, "error": "Cost must be positive"}, 400
    if purchase_type not in ("one-time", "emi", "monthly", "recurring"):
        purchase_type = "one-time"

    result = simulate_affordability(purchase_name, cost, purchase_type, model_name)

    return {
        "ok": True,
        "result": result,
        "engine": result.get("engine", "math"),
        "model_used": model_name,
    }


# ==========================================================================
# AI AGENTS — n8n automation
# --------------------------------------------------------------------------
# Data flow
#   Agents   : Browser -> Flask -> n8n webhook (-> Gemini inside n8n) -> Flask
#              -> SQLite -> Browser
#
# Design notes
#   * Secrets are read ONLY with os.getenv() at call time and are never sent to
#     the browser, logged, or hardcoded.
#   * Flask does all arithmetic (spend, % used, totals). n8n/Gemini only write
#     the human-readable text, and every n8n reply is validated before saving.
#   * n8n never touches the database. Flask sends it only the aggregates it
#     needs (no UTR numbers, no payment methods) and saves the validated reply.
#   * If n8n is not configured / times out / returns bad data, Flask falls back
#     to a built-in Gemini call (and finally to rule-based text), and tells the
#     UI which engine produced the result.
# ==========================================================================

N8N_TIMEOUT = 45
MAX_HTTP_BYTES = 2_000_000
BUDGET_WARN_PERCENT = 80
REMINDER_WINDOW_DAYS = 7

# One n8n Webhook node per agent: <N8N_WEBHOOK_URL>/<path below>
N8N_AGENT_PATHS = {
    "budget": "budget-monitor",
    "expense": "expense-analysis",
    "reminders": "financial-reminders",
    "report": "monthly-report",
}


class ExternalServiceError(Exception):
    """A safe-to-show failure from n8n / Gemini. `kind` drives the HTTP status."""

    def __init__(self, message: str, kind: str = "error"):
        super().__init__(message)
        self.message = message
        self.kind = kind


# --------------------------------------------------------------------------
# Small shared helpers
# --------------------------------------------------------------------------

def _now_iso() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, default=str, ensure_ascii=False).encode("utf-8")).hexdigest()


def _json_body() -> dict:
    data = request.get_json(silent=True)
    return data if isinstance(data, dict) else {}


def _model_from(data: dict) -> str:
    m = str(data.get("model", DEFAULT_MODEL)).strip()
    return m if m in ALLOWED_MODELS else DEFAULT_MODEL


def _s(v, n: int = 400) -> str:
    """Single-line, length-limited string."""
    if v is None:
        return ""
    return re.sub(r"\s+", " ", str(v)).strip()[:n]


def _para(v, n: int = 3000) -> str:
    """Multi-paragraph text (keeps blank lines), length-limited."""
    if v is None:
        return ""
    t = re.sub(r"[ \t]+", " ", str(v)).strip()
    t = re.sub(r"\n{3,}", "\n\n", t)
    return t[:n]


def _str_list(v, max_items: int = 5, n: int = 300) -> list:
    if not isinstance(v, list):
        return []
    out = [_s(x, n) for x in v]
    return [x for x in out if x][:max_items]


def _flag_list(v, max_items: int = 5) -> list:
    if not isinstance(v, list):
        return []
    out = []
    for item in v:
        if isinstance(item, dict):
            title, reason = _s(item.get("title"), 120), _s(item.get("reason"), 300)
            if title:
                out.append({"title": title, "reason": reason})
        elif isinstance(item, str) and _s(item, 200):
            out.append({"title": _s(item, 120), "reason": ""})
    return out[:max_items]


def _shift_month(ym: str, delta: int) -> str:
    y, m = map(int, ym.split("-"))
    idx = y * 12 + (m - 1) + delta
    return f"{idx // 12:04d}-{idx % 12 + 1:02d}"


def _add_one_month(d: date) -> date:
    idx = d.year * 12 + (d.month - 1) + 1
    y, m = idx // 12, idx % 12 + 1
    return date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def _current_month() -> str:
    return date.today().strftime("%Y-%m")


# --------------------------------------------------------------------------
# New tables (SQLite — same database file the app already uses)
# --------------------------------------------------------------------------

_TABLES_READY = False


def ensure_agent_tables():
    """Create the agent tables if they do not exist. Safe to call repeatedly."""
    global _TABLES_READY
    if _TABLES_READY:
        return
    conn = get_db()
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS app_settings (
            key   TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS budget_alerts (
            id               INTEGER PRIMARY KEY AUTOINCREMENT,
            month            TEXT NOT NULL,
            level            INTEGER NOT NULL,          -- 80 or 100
            percent          REAL NOT NULL,
            budget           REAL NOT NULL,
            spent            REAL NOT NULL,
            remaining        REAL NOT NULL,
            message          TEXT NOT NULL,
            summary          TEXT,
            suggestions_json TEXT,
            engine           TEXT,
            created_at       TEXT NOT NULL,
            dismissed        INTEGER NOT NULL DEFAULT 0,
            UNIQUE (month, level)                        -- no duplicate alerts
        );
        CREATE TABLE IF NOT EXISTS expense_analyses (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            scope       TEXT NOT NULL UNIQUE,            -- 'month:2026-12' or 'tx:42'
            input_hash  TEXT NOT NULL,
            result_json TEXT NOT NULL,
            engine      TEXT,
            created_at  TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS reminders (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            title       TEXT NOT NULL,
            amount      REAL,
            due_date    TEXT NOT NULL,
            recurring   INTEGER NOT NULL DEFAULT 0,
            status      TEXT NOT NULL DEFAULT 'pending', -- pending | paid | dismissed
            message     TEXT,
            notified_at TEXT,
            created_at  TEXT NOT NULL,
            UNIQUE (title COLLATE NOCASE, due_date)      -- no duplicate bills
        );
        CREATE TABLE IF NOT EXISTS monthly_reports (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            month       TEXT NOT NULL UNIQUE,
            input_hash  TEXT NOT NULL,
            stats_json  TEXT NOT NULL,
            result_json TEXT NOT NULL,
            engine      TEXT,
            created_at  TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS research_cache (
            qhash       TEXT PRIMARY KEY,
            question    TEXT NOT NULL,
            result_json TEXT NOT NULL,
            created_ts  INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS user_profile (
            id             INTEGER PRIMARY KEY CHECK (id = 1),   -- legacy; profile now lives in the browser
            full_name      TEXT NOT NULL DEFAULT '',
            email          TEXT NOT NULL DEFAULT '',
            phone          TEXT NOT NULL DEFAULT '',
            dob            TEXT NOT NULL DEFAULT '',
            city           TEXT NOT NULL DEFAULT '',
            occupation     TEXT NOT NULL DEFAULT '',
            monthly_income REAL,
            goal           TEXT NOT NULL DEFAULT '',
            risk           TEXT NOT NULL DEFAULT '',
            avatar         TEXT NOT NULL DEFAULT '',
            updated_at     TEXT
        );
        """
    )
    conn.commit()
    conn.close()
    _TABLES_READY = True


def get_setting(key: str, default=None):
    conn = get_db()
    row = conn.execute("SELECT value FROM app_settings WHERE key = ?", (key,)).fetchone()
    conn.close()
    return row["value"] if row else default


def set_setting(key: str, value) -> None:
    conn = get_db()
    conn.execute(
        "INSERT INTO app_settings (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, str(value)),
    )
    conn.commit()
    conn.close()


# --------------------------------------------------------------------------
# Route protection + error mapping for the new endpoints
# --------------------------------------------------------------------------

def agent_api(write: bool = False):
    """
    Wrap a new /api/... route:
      * write=True  -> requires the custom header `X-Requested-With: FinMate`
                       and a same-origin `Origin` (blocks cross-site form posts).
      * creates the new tables on first use
      * turns known failures into clean JSON errors (never a stack trace)
    NOTE: the original project has no login system, so this is request
    protection, not per-user authentication. See the delivery notes.
    """
    def deco(fn):
        @wraps(fn)
        def wrapper(*args, **kwargs):
            if write:
                if request.headers.get("X-Requested-With") != "FinMate":
                    return {"ok": False, "error": "Missing required request header."}, 400
                origin = request.headers.get("Origin")
                if origin and urlparse(origin).netloc != request.host:
                    return {"ok": False, "error": "Cross-origin requests are not allowed."}, 403
            try:
                ensure_agent_tables()
                return fn(*args, **kwargs)
            except ExternalServiceError as e:
                code = {"config": 503, "timeout": 504, "limit": 429, "empty": 404}.get(e.kind, 502)
                return {"ok": False, "error": e.message, "kind": e.kind}, code
            except ValueError as e:
                return {"ok": False, "error": str(e)}, 400
            except Exception:
                app.logger.exception("Agent route failed: %s", fn.__name__)
                return {"ok": False, "error": "Unexpected server error. Please try again."}, 500
        return wrapper
    return deco


# --------------------------------------------------------------------------
# HTTP + secrets (standard library only — no new dependencies)
# --------------------------------------------------------------------------

def _http_request(method: str, url: str, body: bytes | None, headers: dict, timeout: int):
    """Return (status_code, parsed_json_or_None). Raises ExternalServiceError on network failure."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ExternalServiceError("A configured service URL is invalid.", kind="config")
    req = urllib.request.Request(url, data=body, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            status, raw = resp.status, resp.read(MAX_HTTP_BYTES + 1)
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read(MAX_HTTP_BYTES + 1)
    except (socket.timeout, TimeoutError):
        raise ExternalServiceError("The service took too long to respond.", kind="timeout")
    except urllib.error.URLError as e:
        if isinstance(e.reason, (socket.timeout, TimeoutError)):
            raise ExternalServiceError("The service took too long to respond.", kind="timeout")
        raise ExternalServiceError("Could not reach the service. Check the URL and your network.", kind="network")
    if len(raw) > MAX_HTTP_BYTES:
        raise ExternalServiceError("The service response was too large.")
    try:
        data = json.loads(raw.decode("utf-8")) if raw else {}
    except (ValueError, UnicodeDecodeError):
        data = None
    return status, data


def _env(name: str) -> str:
    return (os.getenv(name) or "").strip()


def n8n_configured() -> bool:
    return bool(_env("N8N_WEBHOOK_URL")) and bool(_env("N8N_WEBHOOK_SECRET"))


def gemini_configured() -> bool:
    key = _env("GEMINI_API_KEY")
    return genai is not None and bool(key) and key != "your_api_key_here"


def gemini_status() -> dict:
    """Plain-English Gemini state for the UI (never contains the key)."""
    if genai is None:
        return {"ok": False, "message": "The google-genai package is not installed. Run: pip install google-genai, then restart the server."}
    key = _env("GEMINI_API_KEY")
    if not key or key == "your_api_key_here":
        return {"ok": False, "message": "GEMINI_API_KEY is not set. Add GEMINI_API_KEY=<your key> to your .env file and restart the server."}
    if _GEMINI_LAST_ERROR:
        return {"ok": True, "message": "Gemini key found, but the last request failed: " + _GEMINI_LAST_ERROR}
    return {"ok": True, "message": "Gemini is connected."}


# --------------------------------------------------------------------------
# n8n — secure webhook client + engine selection
# --------------------------------------------------------------------------

def call_n8n(agent_key: str, data: dict) -> dict:
    """
    POST one agent request to its n8n Webhook node and return the JSON the
    workflow sends back via 'Respond to Webhook'.

    Auth headers sent (verify with a Header Auth credential on the Webhook node,
    and/or recompute the HMAC in a Code node):
      X-FinMate-Secret     = N8N_WEBHOOK_SECRET
      X-FinMate-Timestamp  = unix seconds
      X-FinMate-Signature  = sha256=HMAC_SHA256(secret, timestamp + "." + raw_body)
    """
    base = _env("N8N_WEBHOOK_URL")
    secret = _env("N8N_WEBHOOK_SECRET")
    if not base:
        raise ExternalServiceError("n8n is not configured (N8N_WEBHOOK_URL).", kind="config")
    if not secret:
        raise ExternalServiceError("N8N_WEBHOOK_SECRET is required so webhooks are never unauthenticated.", kind="config")

    request_id = uuid.uuid4().hex
    envelope = {
        "agent": agent_key,
        "request_id": request_id,
        "sent_at": datetime.now(timezone.utc).isoformat(),
        "data": data,
    }
    body = json.dumps(envelope, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    ts = str(int(time.time()))
    signature = hmac.new(secret.encode("utf-8"), ts.encode("ascii") + b"." + body, hashlib.sha256).hexdigest()
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "X-FinMate-Secret": secret,
        "X-FinMate-Timestamp": ts,
        "X-FinMate-Signature": "sha256=" + signature,
        "X-FinMate-Request-Id": request_id,
    }
    url = base.rstrip("/") + "/" + N8N_AGENT_PATHS[agent_key]
    status, resp = _http_request("POST", url, body, headers, N8N_TIMEOUT)

    if status in (401, 403):
        raise ExternalServiceError("n8n rejected the webhook secret.", kind="config")
    if status == 404:
        raise ExternalServiceError("n8n webhook not found. Is the workflow active and the path correct?", kind="config")
    if status >= 400:
        raise ExternalServiceError(f"The n8n workflow failed (HTTP {status}).")
    if isinstance(resp, list):                       # 'All Incoming Items' mode
        resp = resp[0] if resp and isinstance(resp[0], dict) else None
    if not isinstance(resp, dict):
        raise ExternalServiceError("n8n returned an unexpected response.")
    if resp.get("error"):
        raise ExternalServiceError("The n8n workflow reported an error.")
    return resp


def _gemini_json(prompt: str, model: str) -> dict | None:
    """Reuse the existing call_gemini() and parse its JSON reply."""
    text = call_gemini(prompt, model)
    if not text:
        return None
    try:
        d = json.loads(text)
    except ValueError:
        m = re.search(r"\{.*\}", text, re.DOTALL)
        try:
            d = json.loads(m.group(0)) if m else None
        except ValueError:
            d = None
    return d if isinstance(d, dict) else None


def run_agent(agent_key: str, payload: dict, validator, prompt: str, model: str, fallback):
    """
    Engine order:  n8n workflow  ->  built-in Gemini  ->  rule-based fallback().
    Returns (validated_result, engine, warning).
    """
    warning = None
    if n8n_configured():
        try:
            return validator(call_n8n(agent_key, {**payload, "prompt": prompt})), "n8n", None
        except ExternalServiceError as e:
            warning = f"n8n unavailable ({e.message}) Used the built-in analysis instead."
            app.logger.warning("n8n %s failed: %s", agent_key, e.message)
        except ValueError:
            warning = "n8n returned invalid data. Used the built-in analysis instead."
            app.logger.warning("n8n %s returned invalid data", agent_key)
    d = _gemini_json(prompt, model)
    if d:
        try:
            return validator(d), "gemini", warning
        except ValueError:
            pass
    gs = gemini_status()
    reason = gs["message"] if not gs["ok"] or _GEMINI_LAST_ERROR else "Gemini returned an unusable answer."
    return fallback(), "rules", warning or ("A rule-based summary was used. " + reason)


# --------------------------------------------------------------------------
# Month statistics shared by all agents
# --------------------------------------------------------------------------

def get_month_stats(month: str | None = None) -> dict:
    month = month or _current_month()
    rows = [r for r in get_all_transactions() if r["date"].startswith(month)]
    income = sum(r["amount"] for r in rows if r["type"] == "income")
    expense = sum(r["amount"] for r in rows if r["type"] == "expense")
    cats: dict = {}
    for r in rows:
        if r["type"] == "expense":
            c = cats.setdefault(r["category"], {"total": 0.0, "count": 0})
            c["total"] += r["amount"]
            c["count"] += 1
    categories = [
        {
            "category": k,
            "total": round(v["total"], 2),
            "count": v["count"],
            "share_pct": round(v["total"] / expense * 100, 1) if expense else 0,
        }
        for k, v in sorted(cats.items(), key=lambda kv: -kv[1]["total"])
    ]
    exp_rows = sorted((r for r in rows if r["type"] == "expense"), key=lambda r: -r["amount"])
    return {
        "month": month,
        "income": round(income, 2),
        "expense": round(expense, 2),
        "net": round(income - expense, 2),
        "tx_count": len(rows),
        "categories": categories,
        "top_expenses": [
            {"title": r["title"], "amount": r["amount"], "category": r["category"], "date": r["date"]}
            for r in exp_rows[:5]
        ],
    }


# --------------------------------------------------------------------------
# AGENT A — Smart Budget Monitoring
# --------------------------------------------------------------------------

_BUDGET_LOCK = threading.Lock()


def _get_budget() -> float | None:
    v = get_setting("monthly_budget")
    try:
        f = float(v) if v is not None else None
    except ValueError:
        return None
    return f if f and f > 0 else None


def budget_status() -> dict:
    budget = _get_budget()
    stats = get_month_stats()
    spent = stats["expense"]
    status = {"configured": budget is not None, "month": stats["month"], "spent": spent,
              "categories": stats["categories"][:5]}
    if budget is None:
        return status
    percent = round(spent / budget * 100, 1)
    status.update({
        "budget": budget,
        "remaining": round(budget - spent, 2),
        "percent": percent,
        "level": 100 if percent >= 100 else (BUDGET_WARN_PERCENT if percent >= BUDGET_WARN_PERCENT else 0),
    })
    return status


def _alert_message(st: dict) -> str:
    if st["percent"] >= 100:
        return (f"Budget exceeded: you have spent ₹{st['spent']:,.0f}, which is "
                f"₹{abs(st['remaining']):,.0f} over your ₹{st['budget']:,.0f} monthly budget.")
    return (f"You have spent {int(st['percent'])}% of your ₹{st['budget']:,.0f} monthly budget "
            f"(₹{st['spent']:,.0f} spent, ₹{st['remaining']:,.0f} remaining).")


def _v_budget(d: dict) -> dict:
    suggestions = _str_list(d.get("suggestions"), 4, 300)
    if not suggestions:
        raise ValueError("no suggestions")
    return {"summary": _s(d.get("summary"), 300), "suggestions": suggestions}


def _alert_dict(r) -> dict:
    return {
        "id": r["id"], "month": r["month"], "level": r["level"], "percent": r["percent"],
        "budget": r["budget"], "spent": r["spent"], "remaining": r["remaining"],
        "message": r["message"], "summary": r["summary"] or "",
        "suggestions": json.loads(r["suggestions_json"] or "[]"),
        "engine": r["engine"], "created_at": r["created_at"], "dismissed": bool(r["dismissed"]),
    }


def run_budget_agent(model: str = DEFAULT_MODEL, force: bool = False) -> dict:
    """Check the monthly budget; create ONE alert per (month, 80%/100% level)."""
    with _BUDGET_LOCK:                                   # prevents duplicate AI calls / alerts
        st = budget_status()
        base = {"status": st, "alert": None, "created": False, "duplicate": False, "engine": None, "warning": None}
        if not st["configured"] or st["level"] == 0:
            return base                                  # below threshold: no AI call, no cost

        conn = get_db()
        existing = conn.execute("SELECT * FROM budget_alerts WHERE month = ? AND level = ?",
                                (st["month"], st["level"])).fetchone()
        conn.close()
        if existing and not force:
            return {**base, "alert": _alert_dict(existing), "duplicate": True}

        days_left = calendar.monthrange(date.today().year, date.today().month)[1] - date.today().day
        top = ", ".join(f"{c['category']} ₹{c['total']:,.0f} ({c['share_pct']}%)" for c in st["categories"][:4]) or "none"
        prompt = "\n".join([
            "You are FinMate's Budget Monitoring Agent for a user in India.",
            "Return ONLY strict JSON, no markdown:",
            '{"summary": "one sentence", "suggestions": ["suggestion 1", "suggestion 2", "suggestion 3"]}',
            "",
            "Facts:",
            f"- Month: {st['month']} ({days_left} days left)",
            f"- Monthly budget: ₹{st['budget']:,.0f}",
            f"- Spent so far: ₹{st['spent']:,.0f} ({st['percent']}% of budget)",
            f"- Remaining: ₹{st['remaining']:,.0f}",
            f"- Top categories this month: {top}",
            "",
            "Rules: exactly 3 practical suggestions that reference the real categories above and amounts in ₹. "
            "Be supportive, not judgemental. No investment advice.",
        ])
        payload = {"month": st["month"], "budget": st["budget"], "spent": st["spent"], "remaining": st["remaining"],
                   "percent_used": st["percent"], "alert_level": st["level"], "days_left": days_left,
                   "top_categories": st["categories"][:5]}

        def fallback():
            sug = [f"{c['category']} is a top category (₹{c['total']:,.0f}, {c['share_pct']}% of spending). "
                   f"Set a weekly cap for it." for c in st["categories"][:2]]
            if st["remaining"] > 0 and days_left > 0:
                sug.append(f"You can spend about ₹{st['remaining'] / days_left:,.0f} per day for the rest of the month.")
            else:
                sug.append("Pause non-essential purchases until next month.")
            sug.append("Review recent transactions and cancel anything you no longer use.")
            return {"summary": _alert_message(st), "suggestions": sug[:4]}

        result, engine, warning = run_agent("budget", payload, _v_budget, prompt, model, fallback)
        message = _alert_message(st)
        conn = get_db()
        if existing:
            conn.execute(
                "UPDATE budget_alerts SET percent=?, budget=?, spent=?, remaining=?, message=?, summary=?, "
                "suggestions_json=?, engine=?, created_at=? WHERE id=?",
                (st["percent"], st["budget"], st["spent"], st["remaining"], message, result["summary"],
                 json.dumps(result["suggestions"], ensure_ascii=False), engine, _now_iso(), existing["id"]))
        else:
            conn.execute(
                "INSERT OR IGNORE INTO budget_alerts (month, level, percent, budget, spent, remaining, message, "
                "summary, suggestions_json, engine, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                (st["month"], st["level"], st["percent"], st["budget"], st["spent"], st["remaining"], message,
                 result["summary"], json.dumps(result["suggestions"], ensure_ascii=False), engine, _now_iso()))
        conn.commit()
        row = conn.execute("SELECT * FROM budget_alerts WHERE month = ? AND level = ?",
                           (st["month"], st["level"])).fetchone()
        conn.close()
        return {**base, "alert": _alert_dict(row), "created": existing is None, "engine": engine, "warning": warning}


def _auto_budget_check():
    """Runs in a background thread after an expense is saved. Never raises."""
    try:
        ensure_agent_tables()
        if _get_budget():
            run_budget_agent(DEFAULT_MODEL)
    except Exception:
        app.logger.exception("Automatic budget check failed")


def _trigger_budget_check():
    threading.Thread(target=_auto_budget_check, daemon=True).start()


@app.route("/api/agents/budget", methods=["POST"])
@agent_api(write=True)
def api_set_budget():
    """Save the monthly budget, then run the budget agent once."""
    data = _json_body()
    try:
        budget = float(data.get("monthly_budget"))
    except (TypeError, ValueError):
        raise ValueError("Enter a valid monthly budget amount.")
    if not (0 < budget <= 100_000_000):
        raise ValueError("Budget must be between ₹1 and ₹10,00,00,000.")
    set_setting("monthly_budget", budget)
    out = run_budget_agent(_model_from(data))
    return {"ok": True, **out}


@app.route("/api/agents/budget/check", methods=["POST"])
@agent_api(write=True)
def api_budget_check():
    data = _json_body()
    if not _get_budget():
        raise ValueError("Set a monthly budget first.")
    out = run_budget_agent(_model_from(data), force=bool(data.get("force")))
    return {"ok": True, **out}


@app.route("/api/agents/alerts/<int:alert_id>/dismiss", methods=["POST"])
@agent_api(write=True)
def api_dismiss_alert(alert_id):
    conn = get_db()
    cur = conn.execute("UPDATE budget_alerts SET dismissed = 1 WHERE id = ?", (alert_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise ValueError("Alert not found.")
    return {"ok": True}


# --------------------------------------------------------------------------
# AGENT B — Smart Expense Analysis
# --------------------------------------------------------------------------

def _v_expense(d: dict) -> dict:
    summary = _para(d.get("summary"), 800)
    if not summary:
        raise ValueError("no summary")
    return {
        "summary": summary,
        "unusual": _flag_list(d.get("unusual")),
        "unnecessary": _flag_list(d.get("unnecessary")),
        "category_insights": _str_list(d.get("category_insights"), 5, 300),
        "tips": _str_list(d.get("tips"), 4, 300),
    }


def build_expense_context(tx_id: int | None):
    """Deterministic facts + rule-based flags that the AI then explains."""
    rows = list(get_all_transactions())
    expenses = [r for r in rows if r["type"] == "expense"]
    target = None
    month = _current_month()
    if tx_id is not None:
        target = next((r for r in rows if r["id"] == tx_id), None)
        if target is None or target["type"] != "expense":
            raise ValueError("Expense not found.")
        month = target["date"][:7]

    stats = get_month_stats(month)
    month_exp = [r for r in expenses if r["date"].startswith(month)]
    if not month_exp:
        raise ValueError("No expenses found for this period yet.")

    history: dict = {}
    for r in expenses:
        history.setdefault(r["category"], []).append(r["amount"])

    def unusual_reason(r):
        h = history.get(r["category"], [])
        if len(h) < 4:
            return None
        med = statistics.median(h)
        limit = max(2.5 * med, statistics.mean(h) + 1.5 * statistics.pstdev(h))
        if r["amount"] >= limit and r["amount"] > med:
            return f"₹{r['amount']:,.0f} is far above your usual {r['category']} spend (typical ₹{med:,.0f})."
        return None

    dup_counts = Counter((r["title"].lower(), r["amount"], r["date"]) for r in month_exp)
    scan = [target] if target is not None else month_exp
    flags = []
    for r in scan:
        reason = unusual_reason(r)
        if reason:
            flags.append({"title": r["title"], "amount": r["amount"], "date": r["date"], "reason": reason})
        if dup_counts[(r["title"].lower(), r["amount"], r["date"])] > 1:
            flags.append({"title": r["title"], "amount": r["amount"], "date": r["date"],
                          "reason": "Possible duplicate: same name, amount and date appear more than once."})

    recent = [{"title": r["title"], "amount": r["amount"], "category": r["category"], "date": r["date"]}
              for r in month_exp[:15]]
    focus = ({"title": target["title"], "amount": target["amount"], "category": target["category"],
              "date": target["date"]} if target is not None else None)
    scope = f"tx:{tx_id}" if tx_id is not None else f"month:{month}"
    facts = {"scope": scope, "month": month, "month_expense": stats["expense"], "month_income": stats["income"],
             "categories": stats["categories"], "recent_transactions": recent, "focus_transaction": focus,
             "rule_based_flags": flags[:10]}
    return scope, month, facts, stats, flags


@app.route("/api/agents/analyze-expenses", methods=["POST"])
@agent_api(write=True)
def api_analyze_expenses():
    """Analyse one expense (tx_id) or the whole current month."""
    data = _json_body()
    tx_id = data.get("tx_id")
    if tx_id is not None:
        try:
            tx_id = int(tx_id)
        except (TypeError, ValueError):
            raise ValueError("Invalid transaction id.")
    model = _model_from(data)
    scope, month, facts, stats, flags = build_expense_context(tx_id)
    input_hash = _hash(facts)

    conn = get_db()
    row = conn.execute("SELECT * FROM expense_analyses WHERE scope = ?", (scope,)).fetchone()
    conn.close()
    if row and row["input_hash"] == input_hash and not data.get("force"):
        return {"ok": True, "cached": True, "scope": scope, "month": month, "engine": row["engine"],
                "warning": None, "created_at": row["created_at"], "result": json.loads(row["result_json"])}

    prompt = "\n".join([
        "You are FinMate's Expense Analysis Agent for a user in India.",
        "Analyse the spending data below and return ONLY strict JSON, no markdown:",
        '{"summary": "2-3 sentences", "unusual": [{"title": "...", "reason": "..."}], '
        '"unnecessary": [{"title": "...", "reason": "..."}], '
        '"category_insights": ["..."], "tips": ["..."]}',
        "",
        "DATA: " + json.dumps(facts, ensure_ascii=False),
        "",
        "Rules:",
        "- Use only transactions that appear in DATA. Amounts are in ₹.",
        "- 'unusual' = unexpectedly large, duplicated or out-of-pattern items (start from rule_based_flags).",
        "- 'unnecessary' = discretionary or avoidable spending worth reviewing; be kind, not judgemental. Empty list is fine.",
        "- If focus_transaction is present, concentrate on that expense in context.",
        "- Max 3 items per list, max 3 tips. No investment advice.",
    ])

    def fallback():
        top = stats["categories"][0] if stats["categories"] else None
        s = f"You spent ₹{stats['expense']:,.0f} across {sum(c['count'] for c in stats['categories'])} expenses in {month}."
        if top:
            s += f" {top['category']} is the largest category at {top['share_pct']}% of spending."
        disc = [t for t in stats["top_expenses"] if t["category"] in ("Entertainment", "Shopping")][:2]
        return {
            "summary": s,
            "unusual": [{"title": f["title"], "reason": f["reason"]} for f in flags[:3]],
            "unnecessary": [{"title": t["title"], "reason": f"₹{t['amount']:,.0f} of discretionary {t['category']} spending. Worth reviewing."} for t in disc],
            "category_insights": [f"{c['category']}: ₹{c['total']:,.0f} ({c['share_pct']}%)" for c in stats["categories"][:3]],
            "tips": ["Review your largest category first for easy savings.", "Set a monthly limit for discretionary spending."],
        }

    result, engine, warning = run_agent("expense", facts, _v_expense, prompt, model, fallback)
    conn = get_db()
    conn.execute(
        "INSERT INTO expense_analyses (scope, input_hash, result_json, engine, created_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(scope) DO UPDATE SET input_hash=excluded.input_hash, result_json=excluded.result_json, "
        "engine=excluded.engine, created_at=excluded.created_at",
        (scope, input_hash, json.dumps(result, ensure_ascii=False), engine, _now_iso()))
    conn.commit()
    conn.close()
    return {"ok": True, "cached": False, "scope": scope, "month": month, "engine": engine, "warning": warning,
            "created_at": _now_iso(), "result": result}


# --------------------------------------------------------------------------
# AGENT C — Smart Financial Reminders (reminders only; NEVER pays anything)
# --------------------------------------------------------------------------

def _reminder_dict(r) -> dict:
    try:
        days_left = (date.fromisoformat(r["due_date"]) - date.today()).days
    except ValueError:
        days_left = None
    return {"id": r["id"], "title": r["title"], "amount": r["amount"], "due_date": r["due_date"],
            "recurring": bool(r["recurring"]), "status": r["status"], "message": r["message"] or "",
            "notified": bool(r["notified_at"]), "days_left": days_left}


def list_reminders(limit: int = 20) -> list:
    conn = get_db()
    rows = conn.execute("SELECT * FROM reminders WHERE status = 'pending' ORDER BY due_date ASC, id ASC LIMIT ?",
                        (limit,)).fetchall()
    conn.close()
    return [_reminder_dict(r) for r in rows]


def _v_reminders(d: dict) -> dict:
    items = d.get("reminders")
    if not isinstance(items, list):
        raise ValueError("no reminders")
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        try:
            bill_id = int(it.get("bill_id"))
        except (TypeError, ValueError):
            continue
        msg = _s(it.get("message"), 300)
        if msg:
            out.append({"bill_id": bill_id, "message": msg, "notified": bool(it.get("notified"))})
    if not out:
        raise ValueError("no usable reminders")
    return {"reminders": out}


@app.route("/api/agents/reminders", methods=["POST"])
@agent_api(write=True)
def api_add_reminder():
    """Add a bill to watch. Duplicate (same name + due date) is rejected."""
    data = _json_body()
    title = _s(data.get("title"), 80)
    if not title:
        raise ValueError("Bill name is required.")
    try:
        due = date.fromisoformat(str(data.get("due_date", "")).strip())
    except ValueError:
        raise ValueError("Enter a valid due date.")
    if not (2000 <= due.year <= 2100):
        raise ValueError("Enter a valid due date.")
    amount = data.get("amount")
    if amount in (None, ""):
        amount = None
    else:
        try:
            amount = float(amount)
        except (TypeError, ValueError):
            raise ValueError("Enter a valid amount.")
        if not (0 <= amount <= 100_000_000):
            raise ValueError("Enter a valid amount.")
    conn = get_db()
    cur = conn.execute(
        "INSERT OR IGNORE INTO reminders (title, amount, due_date, recurring, created_at) VALUES (?,?,?,?,?)",
        (title, amount, due.isoformat(), 1 if data.get("recurring") else 0, _now_iso()))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise ValueError("That bill with the same due date already exists.")
    return {"ok": True, "reminders": list_reminders()}


@app.route("/api/agents/reminders/<int:rid>/status", methods=["POST"])
@agent_api(write=True)
def api_reminder_status(rid):
    """Mark a bill paid/dismissed (a record only; no payment is made). Monthly bills roll forward."""
    status = str(_json_body().get("status", "")).strip()
    if status not in ("paid", "dismissed"):
        raise ValueError("Status must be 'paid' or 'dismissed'.")
    conn = get_db()
    row = conn.execute("SELECT * FROM reminders WHERE id = ?", (rid,)).fetchone()
    if not row:
        conn.close()
        raise ValueError("Reminder not found.")
    conn.execute("UPDATE reminders SET status = ? WHERE id = ?", (status, rid))
    if status == "paid" and row["recurring"]:
        nxt = _add_one_month(date.fromisoformat(row["due_date"])).isoformat()
        conn.execute(
            "INSERT OR IGNORE INTO reminders (title, amount, due_date, recurring, created_at) VALUES (?,?,?,?,?)",
            (row["title"], row["amount"], nxt, 1, _now_iso()))
    conn.commit()
    conn.close()
    return {"ok": True, "reminders": list_reminders()}


@app.route("/api/agents/reminders/run", methods=["POST"])
@agent_api(write=True)
def api_run_reminders():
    """Generate reminder messages for bills due soon that have not been reminded yet."""
    model = _model_from(_json_body())
    today = date.today()
    conn = get_db()
    rows = conn.execute("SELECT * FROM reminders WHERE status = 'pending' AND (message IS NULL OR message = '') "
                        "ORDER BY due_date ASC LIMIT 20").fetchall()
    conn.close()
    bills = []
    for r in rows:
        left = (date.fromisoformat(r["due_date"]) - today).days
        if left <= REMINDER_WINDOW_DAYS:
            bills.append({"bill_id": r["id"], "title": r["title"], "amount": r["amount"],
                          "due_date": r["due_date"], "days_left": left})
    if not bills:
        return {"ok": True, "generated": 0, "engine": None, "warning": None, "reminders": list_reminders(),
                "message": f"No bills due within {REMINDER_WINDOW_DAYS} days need a new reminder."}

    prompt = "\n".join([
        "You are FinMate's Financial Reminder Agent for a user in India.",
        "Write one short, friendly reminder per bill. You only remind; you never pay anything.",
        "Return ONLY strict JSON, no markdown:",
        '{"reminders": [{"bill_id": 1, "message": "..."}]}',
        "",
        "Today: " + today.isoformat(),
        "BILLS: " + json.dumps(bills, ensure_ascii=False),
        "",
        "Rules: keep bill_id exactly as given; one message per bill, under 30 words; mention name, ₹ amount if known, "
        "and the due date or 'overdue by N days' / 'due today'. Do not ask for card or bank details.",
    ])

    def local_msg(b):
        amt = f" of ₹{b['amount']:,.0f}" if b["amount"] else ""
        if b["days_left"] < 0:
            when = f"was due {abs(b['days_left'])} day(s) ago ({b['due_date']})"
        elif b["days_left"] == 0:
            when = "is due today"
        else:
            when = f"is due in {b['days_left']} day(s) ({b['due_date']})"
        return f"Your {b['title']} bill{amt} {when}. Please pay it on time to avoid late fees."

    def fallback():
        return {"reminders": [{"bill_id": b["bill_id"], "message": local_msg(b), "notified": False} for b in bills]}

    result, engine, warning = run_agent("reminders", {"today": today.isoformat(), "bills": bills},
                                        _v_reminders, prompt, model, fallback)
    by_id = {x["bill_id"]: x for x in result["reminders"]}
    now = _now_iso()
    conn = get_db()
    generated = 0
    for b in bills:                                   # ids we sent only — ignore anything else n8n returns
        x = by_id.get(b["bill_id"])
        msg = x["message"] if x else local_msg(b)
        notified = bool(x and x["notified"] and engine == "n8n")
        conn.execute("UPDATE reminders SET message = ?, notified_at = ? WHERE id = ? AND status = 'pending'",
                     (msg, now if notified else None, b["bill_id"]))
        generated += 1
    conn.commit()
    conn.close()
    return {"ok": True, "generated": generated, "engine": engine, "warning": warning, "reminders": list_reminders()}


# --------------------------------------------------------------------------
# AGENT D — Monthly Financial Report
# --------------------------------------------------------------------------

def _v_report(d: dict) -> dict:
    report = _para(d.get("report"), 3000)
    if not report:
        raise ValueError("no report")
    return {"report": report, "highlights": _str_list(d.get("highlights"), 5, 300),
            "patterns": _str_list(d.get("patterns"), 5, 300),
            "recommendations": _str_list(d.get("recommendations"), 5, 300)}


def build_report_stats(month: str) -> dict:
    stats = get_month_stats(month)
    if stats["tx_count"] == 0:
        raise ValueError("No transactions found for that month.")
    prev = get_month_stats(_shift_month(month, -1))
    today = date.today()
    dim = calendar.monthrange(int(month[:4]), int(month[5:7]))[1]
    days = today.day if month == _current_month() else dim
    stats.update({
        "savings_rate": round(stats["net"] / stats["income"] * 100, 1) if stats["income"] else None,
        "prev_month": prev["month"],
        "prev_expense": prev["expense"],
        "change_pct": round((stats["expense"] - prev["expense"]) / prev["expense"] * 100, 1) if prev["expense"] else None,
        "daily_avg_expense": round(stats["expense"] / days, 2) if days else 0,
        "top_category": stats["categories"][0]["category"] if stats["categories"] else None,
    })
    return stats


def _report_dict(month, stats_json, result_json, engine, created_at, cached=False, warning=None) -> dict:
    return {"month": month, "stats": json.loads(stats_json), "result": json.loads(result_json),
            "engine": engine, "created_at": created_at, "cached": cached, "warning": warning}


@app.route("/api/agents/monthly-report", methods=["POST"])
@agent_api(write=True)
def api_monthly_report():
    data = _json_body()
    month = str(data.get("month") or _current_month()).strip()
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        raise ValueError("Month must look like 2026-12.")
    model = _model_from(data)
    stats = build_report_stats(month)
    input_hash = _hash(stats)

    conn = get_db()
    row = conn.execute("SELECT * FROM monthly_reports WHERE month = ?", (month,)).fetchone()
    conn.close()
    if row and row["input_hash"] == input_hash and not data.get("force"):
        return {"ok": True, "report": _report_dict(month, row["stats_json"], row["result_json"],
                                                   row["engine"], row["created_at"], cached=True)}

    prompt = "\n".join([
        "You are FinMate's Monthly Financial Report Agent for a user in India.",
        "Write a clear monthly report from the DATA. Return ONLY strict JSON, no markdown:",
        '{"report": "3 short paragraphs separated by blank lines", "highlights": ["..."], '
        '"patterns": ["..."], "recommendations": ["..."]}',
        "",
        "DATA: " + json.dumps(stats, ensure_ascii=False),
        "",
        "Rules: use only numbers present in DATA (₹). Cover income, expenses, savings, category mix and the "
        "change versus the previous month. 3-4 highlights, 2-4 patterns, 3 recommendations. "
        "Friendly, factual, no investment advice.",
    ])

    def fallback():
        paras = [f"In {month} you earned ₹{stats['income']:,.0f} and spent ₹{stats['expense']:,.0f}, "
                 f"leaving a net of ₹{stats['net']:,.0f}."]
        if stats["savings_rate"] is not None:
            paras[0] += f" Your savings rate was {stats['savings_rate']}%."
        if stats["categories"]:
            c = stats["categories"][0]
            paras.append(f"{c['category']} was your biggest expense category at ₹{c['total']:,.0f} ({c['share_pct']}% of spending).")
        if stats["change_pct"] is not None:
            direction = "higher" if stats["change_pct"] > 0 else "lower"
            paras.append(f"Spending was {abs(stats['change_pct'])}% {direction} than {stats['prev_month']}.")
        return {
            "report": "\n\n".join(paras),
            "highlights": [f"Income ₹{stats['income']:,.0f}", f"Expenses ₹{stats['expense']:,.0f}", f"Net ₹{stats['net']:,.0f}"],
            "patterns": [f"{c['category']}: ₹{c['total']:,.0f} ({c['share_pct']}%)" for c in stats["categories"][:3]],
            "recommendations": ["Review your top category for savings.", "Move a fixed amount to savings right after income arrives."],
        }

    result, engine, warning = run_agent("report", stats, _v_report, prompt, model, fallback)
    created = _now_iso()
    conn = get_db()
    conn.execute(
        "INSERT INTO monthly_reports (month, input_hash, stats_json, result_json, engine, created_at) VALUES (?,?,?,?,?,?) "
        "ON CONFLICT(month) DO UPDATE SET input_hash=excluded.input_hash, stats_json=excluded.stats_json, "
        "result_json=excluded.result_json, engine=excluded.engine, created_at=excluded.created_at",
        (month, input_hash, json.dumps(stats, ensure_ascii=False), json.dumps(result, ensure_ascii=False), engine, created))
    conn.commit()
    conn.close()
    return {"ok": True, "report": _report_dict(month, json.dumps(stats), json.dumps(result), engine, created, warning=warning)}


@app.route("/api/agents/monthly-report/<month>")
@agent_api()
def api_get_monthly_report(month):
    if not re.match(r"^\d{4}-(0[1-9]|1[0-2])$", month):
        raise ValueError("Month must look like 2026-12.")
    conn = get_db()
    row = conn.execute("SELECT * FROM monthly_reports WHERE month = ?", (month,)).fetchone()
    conn.close()
    if not row:
        return {"ok": True, "report": None}
    return {"ok": True, "report": _report_dict(month, row["stats_json"], row["result_json"], row["engine"],
                                               row["created_at"], cached=True)}


# --------------------------------------------------------------------------
# Dashboard overview (one call on page load)
# --------------------------------------------------------------------------

@app.route("/api/agents/overview")
@agent_api()
def api_agents_overview():
    month = _current_month()
    conn = get_db()
    alerts = conn.execute("SELECT * FROM budget_alerts WHERE dismissed = 0 ORDER BY month DESC, level DESC LIMIT 5").fetchall()
    analysis = conn.execute("SELECT * FROM expense_analyses WHERE scope = ?", (f"month:{month}",)).fetchone()
    report = conn.execute("SELECT * FROM monthly_reports WHERE month = ?", (month,)).fetchone()
    conn.close()
    return {
        "ok": True,
        "month": month,
        "integrations": {"n8n": n8n_configured(), "gemini": gemini_configured()},
        "gemini_status": gemini_status(),
        "budget": budget_status(),
        "alerts": [_alert_dict(a) for a in alerts],
        "analysis": ({"scope": analysis["scope"], "engine": analysis["engine"], "created_at": analysis["created_at"],
                      "result": json.loads(analysis["result_json"])} if analysis else None),
        "reminders": list_reminders(),
        "report": (_report_dict(month, report["stats_json"], report["result_json"], report["engine"],
                                report["created_at"], cached=True) if report else None),
    }


# --------------------------------------------------------------------------
# User profile — now stored ONLY in the browser (localStorage key "finmate_user_profile")
# --------------------------------------------------------------------------
# The server never stores or serves profile details, so sharing this project folder
# never exposes anyone's personal profile. The legacy `user_profile` table is kept
# (and emptied by the reset below) only so an older finmate.db can be cleaned.


# --------------------------------------------------------------------------
# Logout & Reset Demo
# --------------------------------------------------------------------------

_RESET_TABLES = (
    "transactions", "budget_alerts", "expense_analyses", "reminders",
    "monthly_reports", "app_settings", "user_profile",
)


@app.route("/api/reset-demo", methods=["POST"])
@agent_api(write=True)
def api_reset_demo():
    """Wipe all app data and restore the original sample transactions."""
    init_db()   # make sure the base `transactions` table exists (no-op when it does)
    conn = get_db()
    try:
        for table in _RESET_TABLES:          # fixed whitelist, never user input
            conn.execute(f"DELETE FROM {table}")
        try:                                 # restart AUTOINCREMENT ids from 1
            marks = ",".join("?" for _ in _RESET_TABLES)
            conn.execute(f"DELETE FROM sqlite_sequence WHERE name IN ({marks})", _RESET_TABLES)
        except sqlite3.OperationalError:
            pass                             # no AUTOINCREMENT table yet
        seed_sample_transactions(conn)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()
    return {"ok": True, "message": "Demo reset to default sample data."}


# --------------------------------------------------------------------------
# Start
# --------------------------------------------------------------------------

if __name__ == "__main__":
    init_db()
    ensure_agent_tables()
    app.run(debug=True)