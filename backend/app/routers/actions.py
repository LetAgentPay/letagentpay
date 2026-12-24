from html import escape

from fastapi import APIRouter, Depends, Form, Query
from fastapi.responses import HTMLResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.database import get_db
from app.services.action_tokens import (
    ActionPreview,
    ActionResult,
    execute_action_token,
    preview_action_token,
)

router = APIRouter(prefix="/api/v1/requests", tags=["actions"])


def _layout(title: str, content: str) -> str:
    return f"""\
<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>{escape(title)} — LetAgentPay</title>
  <style>
    body {{
      font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
      display: flex; justify-content: center; align-items: center;
      min-height: 100vh; margin: 0; background: #fafafa;
    }}
    .card {{
      background: #fff; border-radius: 12px; padding: 40px;
      box-shadow: 0 1px 3px rgba(0,0,0,0.1); text-align: center;
      max-width: 400px; width: 90%;
    }}
    .icon {{ font-size: 48px; margin-bottom: 16px; }}
    h1 {{ font-size: 20px; margin: 0 0 8px; }}
    p {{ color: #666; margin: 0 0 24px; }}
    ul {{ list-style: none; padding: 0; margin: 0 0 16px; text-align: left; }}
    li {{ margin: 4px 0; overflow-wrap: anywhere; }}
    a, button {{
      display: inline-block; background: #0a0a0a; color: #fff;
      padding: 10px 20px; border-radius: 6px; text-decoration: none;
      font-weight: 500; font-size: 14px; border: 0; cursor: pointer;
    }}
  </style>
</head>
<body>
  <div class="card">
{content}
  </div>
</body>
</html>"""


def _html_page(title: str, message: str, success: bool) -> str:
    color = "#16a34a" if success else "#dc2626"
    icon = "&#10003;" if success else "&#10007;"
    dashboard_url = f"{settings.frontend_url}/dashboard"
    return _layout(
        title,
        f"""\
    <div class="icon" style="color: {color}">{icon}</div>
    <h1>{escape(title)}</h1>
    <p>{escape(message)}</p>
    <a href="{dashboard_url}">Open Dashboard</a>""",
    )


def _confirm_page(preview: ActionPreview) -> str:
    req = preview.request
    details = [
        ("Agent", req.agent.name),
        ("Amount", f"{req.amount} {req.currency or ''}"),
        ("Category", req.category),
        ("Merchant", req.merchant),
        ("Description", req.description),
    ]
    rows = "".join(
        f"<li><strong>{label}:</strong> {escape(str(value))}</li>"
        for label, value in details
        if value
    )
    # No action attribute: the form posts back to this URL. The handler reads
    # the token from the form body only.
    return _layout(
        "Review Purchase Request",
        f"""\
    <h1>Purchase request</h1>
    <ul>{rows}</ul>
    <p>Nothing happens until you press a button.</p>
    <form method="post">
      <button style="background: #16a34a" name="token"
              value="{escape(preview.approve_token)}">Approve</button>
      <button style="background: #dc2626" name="token"
              value="{escape(preview.reject_token)}">Reject</button>
    </form>""",
    )


@router.get("/action")
async def show_action_confirmation(
    token: str = Query(...),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Confirmation page for an approve/reject link from an email.

    GET never executes the action: mail scanners and link previews open
    every link in a message. The page's buttons POST the token.
    """
    preview = await preview_action_token(db, token)
    if isinstance(preview, ActionResult):
        return HTMLResponse(
            _html_page("Nothing to Review", preview.message, success=False),
            status_code=400,
        )
    return HTMLResponse(_confirm_page(preview))


@router.post("/action")
async def handle_action_token(
    token: str = Form(...),
    db: AsyncSession = Depends(get_db),
) -> HTMLResponse:
    """Execute a one-time action token (approve/reject) from the confirmation page."""
    result = await execute_action_token(db, token)

    if result.success:
        title = "Request Approved" if result.action == "approve" else "Request Rejected"
        return HTMLResponse(_html_page(title, result.message, success=True))
    else:
        return HTMLResponse(
            _html_page("Action Failed", result.message, success=False),
            status_code=400,
        )
