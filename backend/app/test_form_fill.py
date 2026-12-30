from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread

from app.services import (
    _classify_text,
    _dropdown_kind,
    _fill_preferences,
    _is_placeholder_choice,
    _option_matches_prefs,
    _sender_values,
    submit_contact_form,
)


FORM_HTML = """<!doctype html>
<html>
<body>
  <h1>Contact</h1>
  <form id="contact">
    <input name="name" placeholder="YOUR NAME" required>
    <input name="title" placeholder="YOUR TITLE">
    <input name="phone" placeholder="PHONE NUMBER" required>
    <input name="email" type="email" placeholder="YOUR EMAIL" required>
    <input name="company" placeholder="COMPANY">
    <select name="hear" required>
      <option value="How did you hear about us?">How did you hear about us?</option>
      <option value="Google">Google</option>
      <option value="Social Media">Social Media</option>
      <option value="Referral">Referral</option>
    </select>
    <select name="looking" required>
      <option value="">What are you looking for?</option>
      <option value="Consulting">Consulting</option>
      <option value="Connection">Connection</option>
      <option value="Training">Training</option>
    </select>
    <select name="country" required>
      <option value="Country">Country</option>
      <option value="Egypt">Egypt</option>
      <option value="India">India</option>
    </select>
    <input name="city" placeholder="City">
    <input name="state" placeholder="State">
    <textarea name="notes" placeholder="EXTRA NOTES" required></textarea>
    <button type="submit">SUBMIT</button>
  </form>
  <label class="consent">
    <input type="checkbox" required>
    I agree to be contacted regarding this enquiry and understand that my information will be used only to respond to my request.
  </label>
</body>
</html>
"""


def test_classifies_requested_fields():
    assert _classify_text("how did you hear about us", "text", "input") == "source"
    assert _classify_text("what are you looking for", "text", "input") == "service"
    assert _classify_text("your title", "text", "input") == "designation"
    assert _classify_text("job title", "text", "input") == "designation"
    assert _classify_text("country", "text", "input") == "country"
    assert _classify_text("city", "text", "input") == "city"
    assert _classify_text("state", "text", "input") == "state"
    assert _dropdown_kind("HOW DID YOU HEAR ABOUT ASPIRE") == "source"
    assert _dropdown_kind("What are you looking for?") == "service"


def test_sender_defaults_match_requested_values():
    values = _sender_values(
        {"name": "Ada", "email": "ada@example.com", "phone": "9999999999", "company": "Acme"},
        "Business enquiry",
        "Hello",
    )
    assert values["source"] == "Social Media"
    assert values["service"] == "Connection"
    assert values["designation"] == "Marketing Agency"
    assert values["country"] == "India"
    assert values["city"] == "Pune"
    assert values["state"] == "Maharashtra"


def test_placeholder_dropdowns_are_treated_as_empty():
    assert _is_placeholder_choice("How did you hear about us?")
    assert _is_placeholder_choice("What are you looking for?")
    assert _is_placeholder_choice("Country")
    assert not _is_placeholder_choice("Social Media")
    prefs = _fill_preferences()
    assert _option_matches_prefs("Social Media", prefs["source"])
    assert _option_matches_prefs("Connection", prefs["service"])
    assert _option_matches_prefs("India", prefs["country"])


class _FormHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        body = FORM_HTML.encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format, *args):
        return


def test_playwright_fills_requested_fields_and_consent_checkbox():
    server = ThreadingHTTPServer(("127.0.0.1", 0), _FormHandler)
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        url = f"http://127.0.0.1:{server.server_address[1]}/contact"
        result = submit_contact_form(
            url,
            {
                "name": "Ada Lovelace",
                "email": "ada@example.com",
                "phone": "9876543210",
                "company": "Analytical Engines",
                "website": "https://example.com",
            },
            "We would like to connect about a partnership.",
            subject="Business enquiry",
            dry_run=True,
        )
    finally:
        server.shutdown()
        server.server_close()

    assert result["form_submit_status"] == "dry_run", result
    filled = " | ".join(result.get("form_fields_filled") or []).lower()
    assert "social media" in filled
    assert "connection" in filled
    assert "marketing agency" in filled
    assert "india" in filled
    assert "pune" in filled
    assert "maharashtra" in filled
    assert "checkbox" in filled
    assert "consulting" not in filled
    assert "egypt" not in filled
