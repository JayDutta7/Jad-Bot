"""Expense & Budget Service with parameterized SQL queries, input validation, and explicit connection management."""
import calendar
import math
import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from typing import Any, Dict, Iterator, List, Optional
from zoneinfo import ZoneInfo

try:
    import pandas as pd  # type: ignore
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

try:
    from src.core.config import EXPENSES_DB_PATH, TIMEZONE
except ImportError:
    EXPENSES_DB_PATH = "jad_expenses.db"
    TIMEZONE = "Asia/Kolkata"


class ExpenseService:
    """Tracks daily expenses and generates monthly summaries safely."""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = os.path.abspath(db_path or EXPENSES_DB_PATH)
        db_dir = os.path.dirname(self.db_path)
        if db_dir and not os.path.exists(db_dir):
            os.makedirs(db_dir, exist_ok=True)
        self._init_db()

    @contextmanager
    def _get_connection(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        try:
            conn.row_factory = sqlite3.Row
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    def _now(self) -> datetime:
        try:
            return datetime.now(ZoneInfo(TIMEZONE))
        except Exception:
            return datetime.now()

    def _init_db(self) -> None:
        with self._get_connection() as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT DEFAULT 'USD',
                    category TEXT NOT NULL,
                    description TEXT
                );
            """)

    def log_expense(
        self,
        amount: float,
        category: str,
        description: str = "",
        currency: str = "USD",
    ) -> int:
        if isinstance(amount, bool):
            raise ValueError("Amount must be a number.")
        amt = float(amount)
        if not math.isfinite(amt) or amt <= 0:
            raise ValueError("Expense amount must be a positive finite number.")

        clean_cat = str(category or "").strip()[:80]
        if not clean_cat:
            raise ValueError("Expense category cannot be empty.")

        clean_curr = str(currency or "USD").strip().upper()[:10] or "USD"
        clean_desc = str(description or "").strip()[:300]
        now_iso = self._now().isoformat()

        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO expenses (date, amount, currency, category, description) VALUES (?, ?, ?, ?, ?)",
                (now_iso, amt, clean_curr, clean_cat, clean_desc),
            )
            return int(cursor.lastrowid)

    def get_monthly_summary(self, year: int, month: int) -> Dict[str, Any]:
        y = int(year)
        m = int(month)
        if not (1970 <= y <= 2100 and 1 <= m <= 12):
            raise ValueError("Invalid year or month.")

        year_str = f"{y:04d}"
        month_str = f"{m:02d}"

        with self._get_connection() as conn:
            if PANDAS_AVAILABLE:
                query = """
                    SELECT date, amount, currency, category
                    FROM expenses
                    WHERE strftime('%Y', date) = ?
                    AND strftime('%m', date) = ?
                """
                df = pd.read_sql_query(query, conn, params=(year_str, month_str))
                if df.empty:
                    return {"total_spent": 0.0, "by_category": {}, "average_daily": 0.0}
                total_spent = float(df["amount"].sum())
                by_category = {str(k): float(v) for k, v in df.groupby("category")["amount"].sum().to_dict().items()}
            else:
                cursor = conn.cursor()
                cursor.execute(
                    """
                    SELECT amount, category
                    FROM expenses
                    WHERE strftime('%Y', date) = ?
                    AND strftime('%m', date) = ?
                    """,
                    (year_str, month_str),
                )
                rows = cursor.fetchall()
                if not rows:
                    return {"total_spent": 0.0, "by_category": {}, "average_daily": 0.0}
                total_spent = 0.0
                by_category = {}
                for row in rows:
                    val = float(row["amount"])
                    cat = str(row["category"])
                    total_spent += val
                    by_category[cat] = by_category.get(cat, 0.0) + val

        now = self._now()
        if now.year == y and now.month == m:
            days_elapsed = now.day
        else:
            days_elapsed = calendar.monthrange(y, m)[1]

        average_daily = total_spent / max(1, days_elapsed)
        return {
            "total_spent": total_spent,
            "by_category": by_category,
            "average_daily": float(average_daily),
        }

    def get_recent_expenses(self, limit: int = 5) -> List[Dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 100))
        with self._get_connection() as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT * FROM expenses ORDER BY date DESC LIMIT ?", (safe_limit,))
            return [dict(row) for row in cursor.fetchall()]
