import sqlite3
from datetime import datetime

try:
    import pandas as pd
    PANDAS_AVAILABLE = True
except ImportError:
    PANDAS_AVAILABLE = False

class ExpenseService:
    def __init__(self, db_path="jad_expenses.db"):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS expenses (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    date TEXT NOT NULL,
                    amount REAL NOT NULL,
                    currency TEXT DEFAULT 'USD',
                    category TEXT NOT NULL,
                    description TEXT
                );
            """)
            conn.commit()

    def log_expense(self, amount: float, category: str, description: str = "", currency: str = "USD") -> int:
        now = datetime.now().isoformat()
        with sqlite3.connect(self.db_path) as conn:
            cursor = conn.cursor()
            cursor.execute(
                "INSERT INTO expenses (date, amount, currency, category, description) VALUES (?, ?, ?, ?, ?)",
                (now, amount, currency, category, description)
            )
            conn.commit()
            return cursor.lastrowid

    def get_monthly_summary(self, year: int, month: int) -> dict:
        if not PANDAS_AVAILABLE:
            return {"error": "Pandas library not available for analysis."}
            
        with sqlite3.connect(self.db_path) as conn:
            query = f"""
                SELECT date, amount, currency, category 
                FROM expenses 
                WHERE strftime('%Y', date) = '{year:04d}' 
                AND strftime('%m', date) = '{month:02d}'
            """
            df = pd.read_sql_query(query, conn)

        if df.empty:
            return {"total_spent": 0, "by_category": {}, "average_daily": 0}

        total_spent = df["amount"].sum()
        by_category = df.groupby("category")["amount"].sum().to_dict()
        
        # Calculate days in month elapsed
        now = datetime.now()
        if now.year == year and now.month == month:
            days_elapsed = now.day
        else:
            # Just approximation for full month if not current
            days_elapsed = 30 
            
        average_daily = total_spent / max(1, days_elapsed)

        return {
            "total_spent": float(total_spent),
            "by_category": {k: float(v) for k, v in by_category.items()},
            "average_daily": float(average_daily)
        }

    def get_recent_expenses(self, limit: int = 5) -> list[dict]:
        with sqlite3.connect(self.db_path) as conn:
            conn.row_factory = sqlite3.Row
            cursor = conn.cursor()
            cursor.execute(
                "SELECT * FROM expenses ORDER BY date DESC LIMIT ?", (limit,)
            )
            return [dict(row) for row in cursor.fetchall()]
