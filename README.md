# LeadPilot — ready-to-configure starter

LeadPilot discovers businesses through an Apify Actor, visits public business websites, extracts visible email/phone/contact-page details, detects contact forms, and stores results in MongoDB. It includes a React campaign dashboard with per-user login.
-
## Important: what is and isn't automatic
- Business discovery and public website contact extraction are automated.
- Contact forms can be submitted when the campaign creator explicitly enables submission and supplies sender details and a message template. The worker supports conventional HTML forms; it skips CAPTCHA/anti-bot challenges, cross-domain form actions, unsupported forms, and unknown required fields. A successful HTTP response is recorded as a submission attempt, not proof of delivery.
- Provider credentials and a valid provider account are required for real searches. Apify additionally requires an Actor ID and the input schema expected by that Actor.
- This is a runnable MVP foundation, not a claim of production certification. Test with a small campaign before scaling.

## Requirements
- Python 3.11 or 3.12
- Node.js 20+
- MongoDB running locally OR a MongoDB Atlas connection string
- An Apify token + Actor ID

## Windows quick start (no Docker, no Redis required)

1. Extract this ZIP.
2. Ensure MongoDB is running. If you use Atlas, copy its connection string.
3. In the project root, copy `.env.example` into the backend as `.env`:
   `copy .env.example backend\\.env`
4. Open `backend/.env` and set:
   - `MONGODB_URL` to your MongoDB URI
   - `APIFY_API_TOKEN` and `APIFY_ACTOR_ID`
   - `DEFAULT_PROVIDER=apify`
5. Start backend in Terminal 1:
   ```powershell
   cd backend
   py -3.12 -m venv venv
   .\venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
   ```
   If `py -3.12` is unavailable, use `python -m venv venv`.
6. Start frontend in Terminal 2:
   ```powershell
   cd frontend
   npm install
   npm run dev
   ```
7. Open http://localhost:5173. API docs: http://127.0.0.1:8000/docs.
8. Create a campaign with a business query and city. Start with 5–10 leads to verify provider output before trying 100.

## LinkedIn Leads

The sidebar has a separate **LinkedIn Leads** section. LinkedIn campaigns and leads are shared by every signed-in user, and any of them can manage a campaign. A LinkedIn campaign takes a name and up to 100 public profile URLs. Every day at 5:00 PM it collects the comments each profile wrote **on other people's posts in the last 24 hours**, stores the original post and author, and optionally enriches the original post author with publicly available business details. Each run skips comments already saved for that campaign, and each post appears only once per campaign even when several profiles comment on it. **Run now** collects the last 24 hours immediately, and **Pause** stops future daily runs. **Resume** asks separately for permission to fill contact forms and to send emails. Click a campaign on the dashboard to open it. **Edit campaign** changes the name, profiles, follow-up sequence, sender details, messages, and outreach settings; edits apply from the next run, and leads already in an email sequence keep their current follow-up days. Leads can be marked **Relevant** or **Not relevant** in the last column and filtered by that mark. **Delete** removes a campaign and its leads, and the **All profiles** dropdown filters leads by the profiles that commented.

Each LinkedIn lead is classified into one of 14 industry categories using only the company website. Leads without a website have no category. Failed attempts are retried about every 30 minutes while the backend is running. The LinkedIn leads table shows a Category column and a Category filter. The same category is included when Gemini writes outreach emails.

When contact-form filling is enabled, the campaign continues after lead collection. For each lead it uses a website already stored in Other information when available. If the post names a different company than the author's profile, the company in the post is used. If no website is stored, Gemini looks up the official site from the post content and company name. Playwright then finds the contact form, Gemini writes a message from the post, and the form is filled. CAPTCHA and unsupported forms are skipped. Each lead shows a form-fill status in the leads table.

If Other information has no email after the usual profile and website enrichment, LeadPilot tries Apify actors in order, and only leads still missing an email move on: Harvest profile scraper in email search mode, `peakydev/leads-scraper`, `memo23/linkedin-email-finder`, `bulkleads/linkedin-email-finder`, `pnda/email-finder` (name and domain), then `actor-forge/domain-email-finder` for a published company mailbox. Each actor is started once with every remaining lead in that batch, because Apify charges for each run. Harvest emails marked "risky" are used too, so some may bounce. Each lead is looked up once per actor; a failed lookup is retried on the next run. The DATE column on LinkedIn leads is the crawl job date.

Optional email outreach: LeadPilot can email every lead. It looks for a public email in the LinkedIn post, then on the company website, and Gemini can search those sources when a plain crawl misses an address. If Other information still has no email, it uses the leads scraper result. The first email is sent immediately. Follow-up delays are set on the campaign form and default to 2 days, then 2 days, then 1 day. Any follow-up sequence of whole days is allowed. Follow-ups go out at 3:00 PM in `LINKEDIN_SCHEDULE_TIMEZONE` (default `Asia/Kolkata`) and stay in the same email thread as the first message. Form messages and emails have separate AI prompts on the campaign form; the email prompt also writes the subject, and follow-ups keep the first email's subject with a `Re:` prefix. Defaults are in `backend/app/default_linkedin_ai_prompt.py`. SMTP must be configured. Replies go to the campaign sender email. Every automated outreach email, including follow-ups, ends with the SocialChamps signature. SocioCreator campaigns use their own prompts and a plain signature built from the campaign's sender details; `SOCIOCREATOR_PROFILE_URL` sets their tracked link. Cancelled campaigns are not emailed. If a bounce comes back, such as address not found or message blocked, LeadPilot stops that lead's follow-ups. Bounce detection reads the sending inbox over IMAP using the SMTP account. Gmail IMAP must be enabled.

Set `PUBLIC_BASE_URL` in `backend/.env` to the public HTTPS origin of this backend, for example `https://leadpilot.example.com`. When that is set, each outreach email includes an open-tracking pixel, and the company profile Drive link is rewritten through LeadPilot so a click is recorded before the recipient is sent to the original file. The leads table then shows **Opened**, **Not opened**, and **Profile clicked**. Each campaign, the LinkedIn Leads page, and **LinkedIn Report** include a tracking view with open and click rates. Open tracking depends on the recipient's mail client loading images, so **Not opened** does not prove the email was unread. `PUBLIC_BASE_URL` must be reachable from the internet; `localhost` will not record opens or clicks.

Opens and clicks on bounced leads are not counted. Opens in the first `EMAIL_OPEN_MIN_DELAY_SECONDS` (60) after sending and opens from known bots are dropped, and repeats within `EMAIL_OPEN_REPEAT_SECONDS` (300) count once. `EMAIL_TRACKING_IGNORED_IPS` can exclude office IPs, but Gmail hides the viewer's IP, so opening a sent email in your own Gmail can still count. **LinkedIn Report** filters by date and campaign and shows form, email, engagement, funnel, daily, and breakdown views.

LeadPilot replaces each recent tracked email in the sender's Sent folder with a copy that has no tracking. Gmail requires the original Sent copy to be permanently deleted for this; LeadPilot backs it up in MongoDB during the swap and restores it if the swap fails. Set `EMAIL_CLEAN_SENT_COPY=false` to turn this off.

Default contact-form answers: How did you hear about us = Social Media, What are you looking for = Connection, Job title = Marketing Agency, Country = India, City = Pune, State = Maharashtra. Consent checkboxes below the form are ticked when they ask to be contacted about the enquiry. Override these with `FORM_FILL_*` in `backend/.env`.

Daily runs need the backend and the Celery worker to stay running; a run missed while they were off starts when they come back. Set `LINKEDIN_DAILY_RUN_HOUR` in `backend/.env` and restart the backend and worker to change the time for all campaigns. A campaign without a timezone uses `Asia/Kolkata`.

Set these in `backend/.env` (the Apify token stays on the backend):

- `APIFY_API_TOKEN` (already used by Website Leads)
- `LINKEDIN_APIFY_ACTOR_ID=khadinakbar/linkedin-user-comments-reactions-scraper` (up to 2,000 comments per profile; post content is a preview of about 280 characters)
- Optional: `LINKEDIN_ENRICHMENT_ACTOR_ID` and `LINKEDIN_COMPANY_ACTOR_ID`
- `LINKEDIN_EMAIL_SEARCH_ACTOR_ID=harvestapi~linkedin-profile-scraper` (first lookup when Other information has no email, about $0.01 per profile searched; blank skips it)
- `LINKEDIN_LEADS_SCRAPER_ACTOR_ID=peakydev/leads-scraper` (second lookup; blank skips it)
- `LINKEDIN_MEMO23_EMAIL_ACTOR_ID=memo23/linkedin-email-finder` (LinkedIn URL; blank skips it)
- `LINKEDIN_BULKLEADS_EMAIL_ACTOR_ID=bulkleads/linkedin-email-finder` (LinkedIn URL; blank skips it)
- `LINKEDIN_PNDA_EMAIL_ACTOR_ID=pnda/email-finder` (name and domain; blank skips it)
- `LINKEDIN_DOMAIN_EMAIL_ACTOR_ID=actor-forge/domain-email-finder` (company mailbox from the domain; blank skips it)

LinkedIn campaigns use the same Redis/Celery discovery worker as Website Leads. Contact-form filling uses the browser worker. Start both workers before creating a LinkedIn campaign with form filling enabled.

## Provider setup

### Apify
Set `APIFY_API_TOKEN` and `APIFY_ACTOR_ID`. `APIFY_ACTOR_INPUT_JSON` must match the exact input schema of your chosen Actor. The app sends the JSON body to Apify's synchronous dataset-items endpoint and includes a best-effort `searchQuery` and `maxItems` field. Different Actors use different input names, so configure this JSON to match your Actor. See https://docs.apify.com/api/v2/getting-started.

## Troubleshooting
- `MongoDB connection failed`: check that MongoDB service is running and `MONGODB_URL` is correct. For Atlas, allow your current IP in Network Access and use the database user credentials.
- `Provider is not configured`: add the required API key/token in `backend/.env` and restart FastAPI.
- Apify returns input validation error: open your Actor page, inspect its Input tab/schema, then set `APIFY_ACTOR_INPUT_JSON` to the required fields. The Actor ID alone is not enough.
- No websites found: try a more specific query/city or another provider.
- Website blocks crawling: the app records the error and moves on; it does not attempt to bypass access controls.

## Forgot password (email OTP)

On the sign-in screen, click **Forgot password?**, enter your email, then enter the 6-digit code that was emailed to you along with a new password. Codes expire after `PASSWORD_RESET_OTP_MINUTES` (default 10), allow `PASSWORD_RESET_MAX_ATTEMPTS` wrong guesses (default 5), and can be resent every `PASSWORD_RESET_RESEND_SECONDS` (default 60). Resetting a password signs out every existing session for that account.

Configure `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_FROM` and `SMTP_SECURITY` in `backend/.env`. For Gmail, use an App Password (Google Account → Security → App passwords). If `SMTP_HOST` is empty, the code is printed in the backend console so you can test locally.

## Admin dashboard

Set `ADMIN_EMAIL` and `ADMIN_PASSWORD` in `backend/.env`, restart the backend, then on the sign-in page choose **Role = Admin** and enter those credentials. Admins see an **Admin dashboard** item in the sidebar with totals across the whole system, a list of every user, and every campaign with its owner. Admins can filter by user, search campaigns, open any campaign's leads, and export Excel files for one campaign, one user, or everyone. All `/api/admin/*` endpoints return 403 for non-admins. Change the admin password by editing `ADMIN_PASSWORD` in `.env` (forgot-password OTP is for regular users only).

## Contact form submission

In the New Campaign dialog, enable automatic contact-form submission and provide sender name, email, and message template. You can use `{{business_name}}` and `{{city}}` in the message. Start with a small, authorized test campaign. Review `form_submit_status` and `form_submit_message` on each lead. Status `submitted` means the form request was sent and received a non-error HTTP response; it does not guarantee the recipient received or read it. Forms protected by CAPTCHA, anti-bot checks, login, or unsupported JavaScript flows require manual handling.

## Why this build doesn't require Redis/Celery
To get your first working end-to-end test with fewer setup steps, this MVP uses FastAPI BackgroundTasks. MongoDB stores campaign and lead data. Redis/Celery can be added when you need durable queues, retries, multiple workers, and larger production workloads. The tradeoff is that background work runs inside the API process and can be interrupted if that process stops.

## VPS deployment (after local test)
Use a Linux VPS, install Python, Node.js, MongoDB/Atlas access, and a reverse proxy such as Nginx. Run the FastAPI app under systemd and serve the built React `frontend/dist` via Nginx. Keep `.env` outside source control. Do not expose MongoDB publicly. Add authentication and HTTPS before exposing this MVP to the public.
