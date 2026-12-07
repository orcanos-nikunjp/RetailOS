"""Read-only reporting views (the semantic layer's tables) and the read-only database role.

Applied by the Alembic migration. They expose no customer names or mobile numbers.
"""

from __future__ import annotations

ROLE = "retailos_reporter"


def view_sql(timezone: str = "Asia/Kolkata") -> list[str]:
    tz = timezone.replace("'", "")
    variant_text = "(SELECT string_agg(value, ' / ' ORDER BY key) FROM jsonb_each_text({col}))"
    return [
        f"""
CREATE OR REPLACE VIEW reports.v_sales_lines AS
SELECT i.store_id, i.id AS invoice_id, i.number AS invoice_number,
       (i.paid_at AT TIME ZONE '{tz}')::date AS sale_date, i.paid_at, i.cashier_id, i.cashier_name, i.customer_id,
       CASE WHEN i.customer_gstin IS NOT NULL THEN 'B2B'
            WHEN i.customer_id IS NOT NULL THEN 'REGISTERED' ELSE 'WALK_IN' END AS customer_type,
       d.name AS department, c.name AS category, l.brand, l.item_code, l.name AS product_name,
       l.variant_attributes->>'size' AS size, l.variant_attributes->>'colour' AS colour,
       {variant_text.format(col="l.variant_attributes")} AS variant,
       l.hsn, l.gst_rate, l.qty, l.qty * l.unit_price AS gross,
       l.line_discount + l.offer_discount + l.bill_discount AS discount,
       l.line_discount AS manual_discount, l.offer_discount, l.bill_discount,
       l.line_total AS net_sales, l.taxable_value, l.cgst, l.sgst, l.igst, l.cgst + l.sgst + l.igst AS tax,
       l.cost_price * l.qty AS cost, l.variant_id, l.department_id, l.category_id
FROM pos.invoice i
JOIN pos.invoice_line l ON l.invoice_id = i.id
LEFT JOIN catalogue.category d ON d.id = l.department_id
LEFT JOIN catalogue.category c ON c.id = l.category_id
WHERE i.status = 'PAID'""",
        f"""
CREATE OR REPLACE VIEW reports.v_invoices AS
SELECT i.store_id, i.id AS invoice_id, i.number, i.status, i.cashier_id, i.cashier_name,
       (COALESCE(i.paid_at, i.created_at) AT TIME ZONE '{tz}')::date AS sale_date, i.paid_at,
       i.customer_id, i.customer_gstin, i.place_of_supply, i.interstate,
       CASE WHEN i.customer_gstin IS NOT NULL THEN 'B2B' ELSE 'B2C' END AS supply_type,
       i.subtotal, i.discount_total, i.line_discount_total, i.offer_discount_total, i.bill_discount_total,
       i.taxable_total, i.tax_total, i.round_off, i.grand_total,
       i.cancelled_at, i.cancelled_by, i.cancel_reason
FROM pos.invoice i WHERE i.status IN ('PAID', 'CANCELLED')""",
        f"""
CREATE OR REPLACE VIEW reports.v_payments AS
SELECT i.store_id, i.cashier_id, (i.paid_at AT TIME ZONE '{tz}')::date AS sale_date, p.mode, p.amount
FROM pos.payment p JOIN pos.invoice i ON i.id = p.invoice_id WHERE i.status = 'PAID'""",
        f"""
CREATE OR REPLACE VIEW reports.v_returns AS
SELECT cn.store_id, cn.id AS credit_note_id, cn.number, (cn.created_at AT TIME ZONE '{tz}')::date AS return_date,
       i.number AS invoice_number, i.cashier_id, cn.reason, cn.refund_mode, l.item_code, l.name AS product_name,
       cl.qty, cl.amount, cl.taxable_value, cl.gst_rate, l.hsn, cl.cgst, cl.sgst, cl.igst, cn.approved_by
FROM pos.credit_note cn
JOIN pos.credit_note_line cl ON cl.credit_note_id = cn.id
JOIN pos.invoice_line l ON l.id = cl.invoice_line_id
JOIN pos.invoice i ON i.id = cn.original_invoice_id""",
        """
CREATE OR REPLACE VIEW reports.v_stock AS
SELECT s.id AS store_id, v.id AS variant_id, v.item_code, p.name AS product_name, d.name AS department,
       c.name AS category, p.brand, v.variant_attributes->>'size' AS size, v.variant_attributes->>'colour' AS colour,
       COALESCE(b.on_hand, 0) AS on_hand, v.cost_price, v.selling_price, v.reorder_level,
       (SELECT max(m.at) FROM inventory.stock_movement m
         WHERE m.variant_id = v.id AND m.store_id = s.id AND m.type = 'SALE') AS last_sale_at,
       (SELECT max(m.at) FROM inventory.stock_movement m
         WHERE m.variant_id = v.id AND m.store_id = s.id AND m.type = 'RECEIPT') AS last_receipt_at
FROM settings.store s
CROSS JOIN catalogue.product_variant v
JOIN catalogue.product p ON p.id = v.product_id
LEFT JOIN inventory.stock_balance b ON b.variant_id = v.id AND b.store_id = s.id
LEFT JOIN catalogue.category d ON d.id = p.department_id
LEFT JOIN catalogue.category c ON c.id = p.category_id
WHERE v.is_active AND p.is_active""",
        """
CREATE OR REPLACE VIEW reports.v_customers_summary AS
SELECT id AS customer_id, gender, source, total_spend, visits, created_at AS first_seen, last_visit_at
FROM customers.customer WHERE anonymised_at IS NULL""",
        f"""
CREATE OR REPLACE VIEW reports.v_offer_redemptions AS
SELECT i.store_id, (r.at AT TIME ZONE '{tz}')::date AS redeemed_on, o.name AS offer_name, o.type AS offer_type,
       r.amount, r.invoice_total, r.coupon_id IS NOT NULL AS with_coupon
FROM offers.offer_redemption r
JOIN offers.offer o ON o.id = r.offer_id
JOIN pos.invoice i ON i.id = r.invoice_id
WHERE NOT r.reversed AND i.status = 'PAID'""",
    ]


def role_sql() -> list[str]:
    return [
        f"""DO $$ BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{ROLE}') THEN CREATE ROLE {ROLE} NOLOGIN; END IF;
END $$""",
        f"GRANT USAGE ON SCHEMA reports TO {ROLE}",
        f"GRANT SELECT ON ALL TABLES IN SCHEMA reports TO {ROLE}",
        f"GRANT {ROLE} TO CURRENT_USER",
    ]
