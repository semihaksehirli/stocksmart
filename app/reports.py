"""Saved reports: a live-data snapshot or one the user writes, always tagged with who made it and how."""
from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import services
from app.models import MovementType, Report, StockMovement, User, utcnow


def snapshot_text(db: Session) -> str:
    """A plain-text report of the shop right now."""
    s = services.dashboard_summary(db)
    lines = [
        f"Inventory report, {utcnow():%Y-%m-%d %H:%M} UTC",
        "",
        f"Products: {s['product_count']}   Units on hand: {s['units_on_hand']}",
        f"Stock value: ${s['inventory_value_cost']:,.2f} at cost, ${s['inventory_value_retail']:,.2f} at retail",
        f"Units sold: {s['units_sold']}   Sales revenue: ${s['sales_revenue']:,.2f}",
        "",
        f"Low stock ({s['low_stock_count']}):",
    ]
    low = services.low_stock(db)
    lines += [f"  - {p.name} [{p.sku}]: {p.quantity} left (reorder at {p.reorder_level})"
              + (f", supplier: {p.supplier.name}" if p.supplier else "") for p in low] or ["  None. Everything is above its reorder level."]
    lines += ["", "Top sellers:"]
    lines += [f"  - {p.name}: {u} sold" for p, u in services.top_sellers(db, 5)] or ["  No sales yet."]
    recent = list(db.scalars(select(StockMovement).order_by(StockMovement.id.desc()).limit(8)))
    lines += ["", "Latest stock changes:"]
    lines += [f"  - {m.created_at:%b %d %H:%M} {m.type} {m.change:+d} {m.product.name} (by {m.recorded_by or 'unknown'})"
              for m in recent] or ["  None yet."]
    return "\n".join(lines)


def create_report(db: Session, user: User, title: Optional[str] = None, body: Optional[str] = None,
                  via: str = "manual") -> Report:
    """Save a report. With no body, a live snapshot is generated. `via` is "manual" or "assistant"."""
    title = (title or "").strip() or f"Inventory report {utcnow():%b %d, %Y}"
    body = (body or "").strip()
    kind = "written" if body else "snapshot"
    if not body:
        body = snapshot_text(db)
    elif via == "assistant":
        # AI-written text can be wrong, so every assistant report carries the real numbers too
        body += "\n\n--- Verified data at the time of this report ---\n" + snapshot_text(db)
    note = None
    if via == "assistant":
        note = f"Created by the AI assistant at the request of {user.username} ({user.role})."
    report = Report(title=title[:120], body=body, kind=kind, created_by=user.username,
                    created_role=user.role, via=via, note=note)
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


def list_reports(db: Session) -> list[Report]:
    return list(db.scalars(select(Report).order_by(Report.id.desc())))


# ---------- downloads ----------

def _file_stem(report: Report) -> str:
    import re
    slug = re.sub(r"[^a-z0-9]+", "-", report.title.lower()).strip("-")[:50] or "report"
    return f"{slug}-{report.created_at:%Y-%m-%d}"


def _how(report: Report) -> str:
    return "AI assistant" if report.via == "assistant" else "Written by hand"


def report_csv(report: Report) -> str:
    """Spreadsheet-friendly: details first, then the report text one line per row."""
    import csv
    import io
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["Title", report.title])
    w.writerow(["Made by", f"{report.created_by} ({report.created_role})"])
    w.writerow(["How", _how(report)])
    w.writerow(["Created", f"{report.created_at:%Y-%m-%d %H:%M} UTC"])
    if report.note:
        w.writerow(["Note", report.note])
    w.writerow([])
    for line in report.body.splitlines():
        w.writerow([line.rstrip()])
    return buf.getvalue()


def report_pdf(report: Report) -> bytes:
    from fpdf import FPDF

    def safe(text: str) -> str:   # the built-in PDF fonts only know Latin-1
        return text.replace("—", "-").replace("–", "-").replace("’", "'").replace("‘", "'") \
            .replace("“", '"').replace("”", '"').encode("latin-1", "replace").decode("latin-1")

    pdf = FPDF(format="Letter")
    pdf.set_auto_page_break(auto=True, margin=15)
    pdf.add_page()
    pdf.set_font("Helvetica", "B", 18)
    pdf.multi_cell(0, 9, safe(report.title), new_x="LMARGIN", new_y="NEXT")
    pdf.set_font("Helvetica", "", 10)
    pdf.set_text_color(90, 98, 110)
    pdf.multi_cell(0, 5, safe(f"Made by {report.created_by} ({report.created_role}) | {_how(report)} | "
                              f"{report.created_at:%b %d, %Y %H:%M} UTC"), new_x="LMARGIN", new_y="NEXT")
    if report.note:
        pdf.multi_cell(0, 5, safe(report.note), new_x="LMARGIN", new_y="NEXT")
    pdf.ln(3)
    pdf.set_draw_color(245, 197, 24)
    pdf.set_line_width(0.8)
    pdf.line(pdf.l_margin, pdf.get_y(), pdf.w - pdf.r_margin, pdf.get_y())
    pdf.ln(4)
    pdf.set_text_color(27, 36, 48)
    pdf.set_font("Courier", "", 10)
    for line in report.body.splitlines() or [""]:
        pdf.multi_cell(0, 5, safe(line) or " ", new_x="LMARGIN", new_y="NEXT")
    pdf.set_y(-12)
    pdf.set_font("Helvetica", "", 8)
    pdf.set_text_color(130, 136, 146)
    pdf.cell(0, 5, "StockSmart", align="C")
    return bytes(pdf.output())
