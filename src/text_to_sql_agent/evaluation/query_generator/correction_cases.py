CORRECTION_CASES = [
    {
        "id": "C01",
        "question": "What is the total net revenue from completed orders?",
        "initial_sql": """
            SELECT invalid_column
            FROM order_items
        """,
        "expected_initial_error_code": "sql_schema_error",
        "reference_sql": """
            SELECT COALESCE(
                SUM(oi.quantity * oi.unit_price * (1 - oi.discount_pct)),
                0
            ) AS total_net_revenue
            FROM order_items oi
            JOIN orders o ON o.order_id = oi.order_id
            WHERE o.status = 'completed'
        """,
        "expected_columns": [
           "total_net_revenue"
        ],
        "preserve_order": True,
    },
    {
        "id": "C02",
        "question": "What is the net revenue by customer region?",
        "initial_sql": """
            SELECT *
            FROM customers
        """,
        "expected_initial_error_code": "sql_parse_error",
        "reference_sql":  """
            SELECT c.region,
                   SUM(oi.quantity * oi.unit_price * (1 - oi.discount_pct))
                       AS net_revenue
            FROM order_items oi
            JOIN orders o ON o.order_id = oi.order_id
            JOIN customers c ON c.customer_id = o.customer_id
            WHERE o.status = 'completed'
            GROUP BY c.region
            ORDER BY c.region
        """,
        "expected_columns": ["region", "net_revenue"],
        "preserve_order": False,
    },
]