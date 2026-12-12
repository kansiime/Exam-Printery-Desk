# Exam Printery Desk

A system for running an exam printery when the owner is not always there. It tracks every exam from the print order to the cash in the owner's hand, and checks for fraud along the way.

**Stack:** Django + Django REST Framework + PostgreSQL (backend), Next.js (phone app, installable and works offline for sales visits), Celery + Redis (SMS and daily summary).

## How it works

| Role | Screens | What they do |
|---|---|---|
| **Super admin (owner)** | Branches, plus every manager screen | Creates branches and gives each a manager, adds anyone to any branch, works in one branch at a time (picker at the top) or looks at all branches together, gets every urgent warning from every branch |
| **Branch manager** | Overview, Term exams, Fraud checks, Printing, Store, Debts, Schools, Cash, Reports, Weekly reports, Team, Change history, QR stickers, Pilot week, Settings (for their branch only) | Runs one branch: posts print orders and prices, creates the branch's printer, store and sales accounts, approves discounts, confirms cash, cancels wrong records, gets the branch's alerts |
| **Printer** | Printing, My activity | Records the copier meter reading and a photo before and after every job, plus copies printed and spoilt sheets |
| **Store keeper** | Store, Cash, My activity | Folds and counts copies (without seeing how many were ordered or printed), records serial numbers, issues copies to sales people, takes returns, receives cash from sales people and hands it to the manager |
| **Sales person** | My field, Debts, My activity | Counts the copies the store gives them and enters that number (they don't see the store's number); only a matching count makes the copies theirs. Records each school sale (school, copies, price, payment, delivery note number and photo, serials), collects debts |

### Term exams (BOT, MOT, EOT and other exams)
- On **Term exams**, the manager orders a Beginning, Mid or End of Term exam (term and year) with the number of copies for each class (orders are counted in copies only): Baby class (B), Middle class (M), Top class (T), P.1 to P.7. “Fill all classes” puts the same number in every class.
- **Other exams during the term** (e.g. P.7 and P.6 mocks, tests): choose “Other exam (mock, test…)”, give it a name (e.g. “Mock 1”) and enter copies only for the classes that sit it. Prices come from Settings → “Other exams by class”. They are printed, counted, sold and closed like the term exams, and appear in Printed per term and the term reports.
- **Settings** (branch manager and super admin) holds each branch's prices per copy: for BOT, MOT and EOT, one price for Baby class to P.3 and one for P.4 to P.7, and one price for any other exam (mocks and so on). Orders only ask how many copies to print and take these prices; the order form shows them. A term exam already running keeps its own prices, which can still be changed for that exam on **Term exams → Prices** (applies to its open orders; sales already made keep their price). The super admin sees and sets every branch's prices; a manager, their own branch's. Every change is kept in the history. On updating, each branch's Settings start with the prices it used last.
- More copies during the term (for some classes) are an **extra order**: order 2, 3… of the same exam.
- Each class of each order is its own print order, so printing, store counts, issuing, sales and every fraud check work as for any print order. Printers get one alert per order.
- **Download Excel** for one exam: Summary, By class, By price band (B–P.3 and P.4–P.7), By order, Printing jobs (meter readings, pages, extra pages, sheets of paper), Store, Schools (copies by class, what each paid and owes), Sales people (copies by class), Debts (every unpaid sale: school, phone, class, order, amount owed, promised date, days since sale, overdue, who sold it), Copies with sales people (issued, counted and accepted, waiting for their count, wrong counts, returned, sold, still holding), Sales. Each extra order is its own line, so a first order of 400 for every class followed by P.7 orders of 300 and 200 on other days shows P.7 as 3 orders and 900 copies on By class, and as three dated lines on By order.
- **Printed per term** (manager and admin): everything printed in a school term. Shows copies, pages, sheets of paper and spoilt sheets for term exams (BOT, MOT and EOT together), other print orders and other copier jobs; term exams class by class with BOT, MOT and EOT side by side; each term exam; by printer, by copier and week by week; and paper given against paper used. Term exams always count in their own term; other printing counts by the date it was printed, within the term's dates (Term 1 January–April, Term 2 May–August, Term 3 September–December, until you set the real dates on that screen). **Download Excel** has all of this plus every term side by side.
- **PDF reports**: every Excel report (a term exam, every term exam compared, printed per term, the business report on Reports) also has **Download PDF**: the same sheets as tables on the business letterhead, with page numbers, totals and wide tables on landscape pages.
- **Sales person's report (PDF or Excel)**: on **My field work**, a sales person picks a period (this term, this month, last month, all time, or chosen dates) and downloads a PDF of: copies received from the store and returned; what they sold, by exam and class and by school; every sale (date, school, copies, price, paid, cash or mobile money, delivery note, serials, what is still owed); debt payments they collected; cash handed to the store; commission; copies and cash with them now; schools that still owe them; and their day closes. The manager gets anyone's from **Reports → Sales people → PDF**, for the period shown there.
- **Store keeper's report (PDF or Excel)**: on the Store screen, a store keeper picks a period and downloads a PDF of: copies they folded and counted from the printers, copies issued to each sales person and whether the sales person's own count matched, returns, final counts at close of term, stock in the store now, cash received from sales people and handed to the manager (confirmed or not), and day closes they checked. Like the Store screen it never shows how many were ordered or printed; classes in a final count are left out of the store keeper's copy until the count is finished. The manager gets any store keeper's from **Reports → Store keepers**.
- **Printer's report (PDF or Excel)**: on the Printing screen, a printer picks a period and downloads a PDF of every job they did: when it started and finished, the copier meter before and after, copies printed, the pages those copies and the spoilt sheets need, extra pages the meter counted above that, and a check on each job (extra pages, missing meter photo, not finished). It also has totals by exam and class, by copier and by day, other copier work, paper used against paper given, and any gap or overlap in the meter next to their jobs. It never shows what the store counted. The manager gets any printer's from **Reports → Printers**. Sample: `docs/sample-printer-report-Peter-Okello.pdf`.
- **Manager's report (PDF or Excel)**: on **Reports**, a branch manager downloads a PDF for a period with two parts. First, the branch: copies printed and sold, sales, money collected, costs, commission and profit; where the cash is today (with sales people, with the store, handed over and not confirmed); what schools owe and how much is overdue; one line for each member of staff (what they did, what they hold now, what to watch); and every problem the system's checks find today. Second, what the manager did: exams ordered, paper given, cash confirmed, expenses, discounts approved or refused (and the value given away), stock counts, school checks, records cancelled with the reason, reported mistakes dismissed, debt payments and notes, and term exams closed. The super admin gets their own report for the branch chosen at the top of the screen, or for every branch with a **By branch** comparison sheet, and any branch manager's report from the same panel. Sample: `docs/sample-manager-report-Mary-Achieng.pdf`.
- **Request more copies**: only the branch manager or the super admin places print orders. When schools want more, a sales person (on **My field work**) or a store keeper whose stock is running low (on **Store**) taps **Request more copies**, picks the exam and class, enters how many and for which schools, and sends it. The manager is alerted (the super admin gets a copy) and sees it at the top of **Overview** with how that class stands: copies ordered, printed, in the store, with sales people and sold. **Approve and print** places the extra order for that class (it becomes the next order of the term exam, e.g. P.7 order 4, or "(more copies 1)" for other exams) and alerts the printer; the manager can approve fewer copies than asked. **Turn down** needs a reason. The person who asked is told either way, can follow their requests and withdraw one still waiting. If a request waits a day the manager is reminded. No requests while a term exam is closing or closed. Store keepers and sales people still never see how many were ordered or printed. Each manager's decisions are listed in their manager's report.
- **Weekly reports, sent automatically**: every Monday from 7am (Kampala time), each person gets their own report for last week (Monday to Sunday): sales people their sales report, store keepers their store report (blind, as on their screen), printers their printing report, branch managers their manager's report and the super admin a report covering every branch. Each PDF is kept on the **Weekly reports** screen (everyone has it in their menu), and the person gets a message in the app and on their phone. If email is set up, it is also emailed as a PDF to everyone with an email address on **Team**. A manager is told when their staff's reports are ready and can open them; the super admin gets one message listing every report sent, and can open them all. A missed Monday is caught up the next time the app is used, and nobody gets the same week twice. **Send last week's now** (managers and super admin) sends any that are missing. Settings: `WEEKLY_REPORTS=0` turns them off; `WEEKLY_REPORT_DAY` (0 = Monday) and `WEEKLY_REPORT_HOUR` change when; for email set `EMAIL_HOST`, `EMAIL_PORT`, `EMAIL_HOST_USER`, `EMAIL_HOST_PASSWORD` and `DEFAULT_FROM_EMAIL` (for Gmail: `smtp.gmail.com`, port 587 and an app password). They go out while anyone uses the app; to send them even when nobody does, also run `python manage.py send_weekly_reports` from a scheduled job (the Render blueprint already adds it to the evening summary job). The PDFs are kept in the database, so the scheduled job can make them on its own machine.
- **Close of term**: when a BOT, MOT or EOT is done, the manager taps **Close this term exam → Start closing**. Store keepers then count the copies of each class left in the store *without seeing the records' number* (their stock figures for that exam are hidden while it closes), and sales people are told to return copies and hand over cash. The screen lists everything that still stops it closing, each with the person who must act: orders never printed, unfinished printing, store counts not done, copies a sales person hasn't counted or still holds, discounts waiting, cash still with a sales person or store keeper, and cash handovers the manager hasn't confirmed. Copies that can no longer be found (printed but not counted by the store, or missing in the final count) are named against the printer, store keeper or counter involved; closing with them needs a written note and "I accept these gaps". Closing locks every class and order of the exam (debts can still be paid); reopening needs a reason. A reminder goes out daily while closing is stuck, and the exam Excel has **Term close** and **Close checklist** sheets.
- **Compare every term exam** in one Excel (optionally one year): copies ordered, copies printed, pages printed, sheets of paper, copies sold, sales value, money collected and debts, each exam by class, plus BOT/MOT/EOT by year.

### Branches
- Every record (print orders, printing, store counts, sales, schools, cash, debts, expenses…) belongs to one branch. Managers and workers see and change only their own branch's records, even by guessing a record's number; a store keeper can only issue copies to sales people of their own branch.
- The super admin picks a branch at the top of the screen to work in it, or **All branches** to see them together (fraud checks then name the branch of each warning). Recording or changing anything needs one branch chosen.
- A branch's alerts go to its manager. The super admin gets them too when the branch has no manager, and always gets urgent warnings.
- Closing a branch (Branches → Edit) keeps its records but stops its people signing in.
- Upgrading a system that already has data: everything recorded so far, and every worker, moves into a new **Main branch**. On a new system, the first branch the super admin adds takes in anything recorded before it.

### Accountability
- Every record keeps who made it, and every change is kept (old → new value) in **Change history**, filtered by person and kind of record.
- Every sign-in is recorded, also wrong passwords, with the device and address.
- Each worker has **My activity**: everything done under their name and each sign-in to their account, so they can spot anything that wasn't them. Managers see everyone in their branch; on **Team**, “See what they did” opens one person's history.

Stock flow: **print order → printed → counted by store → issued → sold or returned**.
Cash flow: **school → sales person → store keeper → owner (confirmed)**. Mobile money goes straight to the business number and is matched against the owner's statement.

### Fraud checks
- **Copier meter:** orders are counted in copies, and the copier meter counts pages, so the system works out the pages per copy from the meter: (pages counted − spoilt sheets) ÷ copies posted. For one paper this must be a whole number (e.g. 12), and every order of the same paper (e.g. P.7 order 1, 2, 3) must come to the same number. If the printer posts 400 copies but prints 450 of a 12-page paper, it comes to 13.5 and is flagged; when another order shows the paper's true length, the extra copies are estimated ("about 50 extra copies"). Every meter page must also belong to a recorded job (gaps are flagged). Readings come with photos.
- **Several printers and copiers:** every printer has their own account and sees all print orders. Whoever presses “Start printing” takes the job; the others see who is printing it, and only that person (or the manager) can post the count. The manager lists the branch's copiers in **Settings → Copiers**, and printers pick one from a list instead of typing its name. A copier runs one job at a time: while it is busy, it can't be picked for another job or for other printing, so two jobs' meter readings never overlap.
- **Blind count:** the store keeper counts without seeing the printed or ordered number; differences are flagged.
- **Blind count by the sales person:** the sales person counts what the store gave them and types the number without seeing it. A different number accepts nothing and urgently alerts the store keeper and manager to recount together; the Excel shows every wrong count.
- **Serial numbers:** counted range, issued ranges, ranges sold to each school. Flags numbers outside the counted range (extra printing), numbers sold twice, and numbers sold by someone never issued them.
- **Paper:** reams given by the owner vs sheets used by the meter, checked in surprise counts.
- **Surprise stock counts** by the owner, with the expected figures hidden until saved.
- **Schools:** each school with a phone number gets an SMS after every sale ("Reply 1 if correct, 2 if not"). Each week the owner also gets a list of schools to phone, and can report schools that have the exams but aren't in the records.
- **Mobile money:** each recorded payment must appear on the owner's statement, pasted in or sent by the payment provider's webhook, with the same amount. A transaction ID can only be used once.
- **Delivery notes:** numbers can't repeat, and every sale needs a photo of the signed note.
- **Fixed prices:** the price per copy comes from Settings (through the print order). Sales people can't change it, on the phone or by any other means.
- **Candidates vs copies:** schools buying far fewer copies than they have candidates are flagged.
- **Nothing is deleted:** the owner cancels records with a reason, workers report mistakes, and every change is kept in history (Django admin → History).

## Run it on your computer

Needs Python 3.12+, Node 22, PostgreSQL 16 (and Redis only if you want background jobs to run separately).

```bash
# 1. Database
createdb printery   # or: psql -c "CREATE USER printery WITH PASSWORD 'printery' CREATEDB;" -c "CREATE DATABASE printery OWNER printery;"

# 2. Backend
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
export DJANGO_DEBUG=1 DJANGO_SECURE_COOKIES=0
python manage.py migrate
python manage.py create_demo_team --password choose-a-password   # owner (super admin), and in "Main branch": manager, printer, store, musa, sarah
python manage.py runserver 8000

# 3. Frontend (new terminal)
cd frontend
npm install
npm run dev
```

Open http://localhost:3000 and sign in as `owner`, `manager`, `printer`, `store`, `musa` or `sarah`.

On the real system, create the owner (super admin) with `python manage.py createsuperuser`. The owner adds branches on **Branches**, and each branch's manager on **Team**; managers then add their own workers.

Tests: `cd backend && python -m pytest` (the full process, every fraud check, offline retries and role permissions).

## Put it online on Render

The repository includes `render.yaml`, a Render Blueprint that creates everything:

| Render service | What it is |
|---|---|
| Neon (not Render) | PostgreSQL database: create it at https://console.neon.tech |
| `exam-printery-api` | Django API and admin, with a 2 GB disk for meter and delivery-note photos |
| `exam-printery-app` | The phone app. **This is the address your team opens.** |
| `exam-printery-daily-summary` | Cron job that texts the owner at 20:37 Kampala time |

1. **Database:** at https://console.neon.tech create a project in **AWS Europe Central 1 (Frankfurt)**, open **Connect**, and copy the connection string. It looks like `postgresql://neondb_owner:…@ep-…-pooler.eu-central-1.aws.neon.tech/neondb?sslmode=require`.
1. Sign in at https://dashboard.render.com, then **New → Blueprint**, and connect the `Exam-Printery-Desk` GitHub repository.
2. Render asks for the values marked `sync: false`:
   - `DATABASE_URL`: the Neon connection string (Render asks twice, once for the API and once for the cron job; paste the same one)
   - `BUSINESS_NAME`: your printery's name
   - `OWNER_USERNAME` and `OWNER_PASSWORD`: your owner login, created on the first deploy (password 8+ characters)
   - `OWNER_PHONE`: for the daily summary and urgent-alert SMS to the super admin (07XXXXXXXX)
   - `AT_API_KEY` and `AT_SENDER_ID`: leave empty until you have Africa's Talking
3. Click **Apply**. The first build takes about 5–10 minutes.
4. Open the **exam-printery-app** URL (for example `https://exam-printery-app.onrender.com`), sign in as the owner, and add your workers on the **Team** screen.

The API, app and cron job use paid "Starter" plans: the free plans sleep after 15 minutes and can't keep photos. Neon's free plan works for a start; it pauses when idle, so the first request after a quiet spell takes a second or two. Check current prices on Render's pricing page.

**Your own domain (optional):** add it to `exam-printery-app` under Settings → Custom Domains. Then set `DJANGO_CSRF_TRUSTED_ORIGINS` to `https://your-domain` in the `printery-settings` environment group.

**SMS later:** in the `printery-settings` group, set `SMS_PROVIDER=africastalking`, `AT_USERNAME`, `AT_API_KEY` and `AT_SENDER_ID`. Point Africa's Talking's incoming messages to `https://YOUR-APP-URL/api/webhooks/sms/?token=` followed by the generated `SMS_WEBHOOK_TOKEN`.

**Backups:** Neon keeps a restore history of the database (its length depends on your Neon plan). Photos are on the API's disk, which Render snapshots daily.

## Put it online on your own server

On a small cloud server (VPS) with Docker:

```bash
cp .env.example .env      # fill in every value
docker compose up -d --build
docker compose exec backend python manage.py createsuperuser
```

This starts PostgreSQL, Redis, Django (gunicorn), a Celery worker, Celery beat (daily summary), Next.js and nginx on port 80. **Add HTTPS before real use**, for example with Caddy or Certbot in front of port 80. Then set `DJANGO_ALLOWED_HOSTS` and `DJANGO_CSRF_TRUSTED_ORIGINS` to your domain.

Back up the `pgdata` and `media` volumes every day (database and photos).

## Notifications

Everyone gets in-app notifications for their part of the work, with a loud alarm, vibration and a pop-up:

| Who | Told when |
|---|---|
| Printers (all of them) | A new print order is posted |
| Owner | Printing starts or finishes (meter readings and photos), the store counts, a sale is made (delivery-note photo), a discount needs approval, a school pays, the store keeper hands over cash, a mistake or forgotten password is reported, and **every new fraud warning** (urgent siren) |
| Store keepers (all of them) | An exam is printed and ready to fold and count |
| A sales person | Copies are issued to them, returns or cash from them are recorded, a discount is decided |
| A store keeper | Their issue is accepted, the owner confirms their cash handover |
| **Super admin** | **A copy of every alert above, from every branch.** Each copy starts with the branch name and says who it was sent to. The admin isn't copied on their own actions, and a repeated warning is copied only once. **Urgent alerts also come by SMS** to the admin's phone (set on Team, or `OWNER_PHONE`); set `ADMIN_URGENT_SMS=0` to stop the SMS |

The app checks for news every 20 seconds while it is open, and screens refresh by themselves. Phones only allow sound after the first tap on the page. With the browser allowed to show notifications, they also appear when the app is in the background. When the app is fully closed nothing rings; that needs Web Push (a possible next step) or SMS.

## Automatic reminders

| Stuck work | Reminder |
|---|---|
| Printing started, not posted | Printer after 3 hours, owner after 6 (urgent) |
| Printed, not counted | Store keepers after 24 hours, owner after 48 |
| Issued copies not accepted | Sales person after 24 hours, owner and store keeper after 48 |
| Cash held more than 2 days | The person holding it and the owner, once a day |
| Promised payment date passed | Sales person and owner, once a week |
| Day not closed | Sales person from 19:00, owner from 21:00 |
| Exam a week past its date with copies still out | Owner: collect them and close the exam |

Reminders run every few minutes while anyone has the app open. To run them even when nobody does, add a scheduled job: `python manage.py run_reminders && python manage.py send_weekly_reports` (for example a Render Cron Job every 30 minutes). The second sends the weekly reports on Monday mornings and does nothing the rest of the week.

## End-of-day closing and closing exams

Each evening every sales person taps **Close my day** and types the copies and cash they physically have. The system compares this with its records and alerts the owner to any gap. The store keeper then confirms it matches (or not) on the Store screen.

When an exam is finished, the owner taps **Close exam** on the Overview. Its records are locked: no more printing, issuing, selling or cancelling until the owner reopens it. Schools can still pay their debts.

## GPS, QR codes and alerts when the app is closed

- **GPS:** each school visit saves the phone's location. The first visit fixes where the school is; later visits recorded more than 5 km away are flagged, and visits without location are listed.
- **QR codes:** on **QR stickers** (owner and printer), make a sheet of stickers for an exam's serial numbers and print it on sticker paper, one per copy. Anyone scanning a copy sees whether it is genuine and which school it was sold to. A copy that was never sold, was printed beyond the count, or has a fake code alerts the owner immediately. The link in each code carries the exam's random code (not its number) and a secret signature for that copy, so it doesn't show how many exams the printery has made and can't be made up. Stickers printed before this change carry the exam's number and still work.
- **Alerts when the app is closed:** in the bell menu, tap **Turn on**. Android phones: works in Chrome. iPhones: first add the app to the Home Screen (Share → Add to Home Screen), open it from there, then turn alerts on. The server makes its own push keys; to use fixed keys set `VAPID_PUBLIC_KEY` / `VAPID_PRIVATE_KEY` (`python manage.py generate_vapid_keys`).

## Reports

**Reports** (owner) shows, for any period: sales value, money collected, costs, commission and profit; profit per exam; each sales person's sales, collections, commission (rate set on Team) and debts; top schools, slow payers, best-selling exams and costs by type. Record costs with **Add an expense** (link a cost to an exam to see that exam's profit). **Download Excel** gives every sale, payment and expense on separate sheets; **Print / PDF** prints the page.

## Help, language and feedback

- Each person sees a short guide for their job the first time they sign in; it's under the account menu → **Help guide** after that.
- **Luganda and Runyankore**: choose on the sign-in page or under **My account**. Menus, buttons, page titles and the guides are translated in `frontend/lib/i18n.tsx` and `components/Guide.tsx`; please have fluent speakers check them. Anything not translated stays in English.
- Anyone can send a problem or idea from the account menu → **Report a problem or idea**. The owner is notified and sees them on **Pilot week**.

## Debt follow-up: notes, promises and WhatsApp

On **Debts**, each school that owes has:
- **A school's full account**: tap a school's name on Debts (or **See all details**, or **Account** on Schools). It shows the school's contact and who sells to them; what it bought, paid, owes and how much is overdue; the last payment; how old the debts are; the latest promise and whether it was kept, broken or is still waiting. Each sale is listed with date, exam and class, copies × price, delivery note number and photo, serials, any discount, the school's SMS reply, the promised date, days overdue, and every payment against it (date, amount, cash or mobile money with its ID, who recorded it, receipt). A **statement** lists every sale and payment in date order with the running balance. Notes, WhatsApp reminders and the manager's checks follow. **Statement PDF** gives a statement of account on the business letterhead to send or hand to the school (also on each school's card on Debts); **Download Excel** gives the same on sheets. A sales person sees only their own sales to the school.
- **Add note or promise**: write what the school said, with an optional promised amount and date. Reminders then follow the newest promised date, and if the date passes without that amount being paid, the owner and sales person get an urgent "promise broken" alert.
- **Remind on WhatsApp**: opens WhatsApp with a ready-written reminder to the school's phone (works on any phone, no setup).
- **Call** and **Record payment**.

**Automatic WhatsApp reminders** (2 days before the promised/due date, when it is missed, then weekly) use the WhatsApp Business Cloud API from Meta:
1. Create a Meta Business account and a WhatsApp Business app (developers.facebook.com → My Apps → Create app → Business → add WhatsApp). Add and verify your business phone number.
2. In WhatsApp Manager create a message template, category **Utility**, language English, with four body variables in this order: school name, amount, date, business name. Example: `Hello {{1}}, this is a reminder that UGX {{2}} for exams is due on {{3}}. Thank you. {{4}}`. Wait for approval.
3. Create a permanent access token (System user with WhatsApp permissions).
4. On the backend set `WHATSAPP_TOKEN`, `WHATSAPP_PHONE_ID` (the phone number ID, not the number), `WHATSAPP_TEMPLATE` (the template name) and, if not English, `WHATSAPP_TEMPLATE_LANG`.

Each reminder is sent once per stage and listed on the school's card ("Overdue reminder sent on WhatsApp ✓"). Meta charges a small fee per business-started conversation. Without these settings nothing is sent automatically and the buttons are used instead.

## Receipts, account lock and change history

- **Receipts:** every sale gets receipt S-000123 and every debt payment P-000045, a PDF with the business name, what was supplied, paid and still owed, and a check code. After saving a sale or payment the app offers **Send on WhatsApp** (a message with a link the school can open without signing in), **Open PDF** and **Copy message**; receipts can also be re-sent from the sales list and Debts. Set `BUSINESS_PHONE` and `BUSINESS_ADDRESS` on the backend to print them on receipts.
- **Account lock:** 5 wrong passwords in a row lock an account for 15 minutes. The owner is alerted and can unlock it sooner on **Team**; resetting the password also unlocks it.
- **Change history** (owner): every record created, changed or cancelled, by whom and when, with old → new values. Filter by person or kind of record.

## Pilot week

**Pilot week** (owner) has a day-by-day checklist for running one real exam batch alongside your paper records, a **paper vs system** comparison for each exam (type your paper figures; differences show in red), and the team's problems and ideas.

## Your own domain

1. Buy a domain (for example from a Ugandan registrar or Namecheap), e.g. `edgarprintery.com`.
2. In Render, open the **frontend** service → **Settings → Custom Domains → Add**, enter e.g. `app.edgarprintery.com`, and add the DNS record Render shows (a CNAME) at your domain registrar. Render adds HTTPS by itself.
3. In the **backend** service → **Environment**, set `DJANGO_CSRF_TRUSTED_ORIGINS` to `https://app.edgarprintery.com` (comma-separate if you keep the onrender address too).
4. Your team then opens `https://app.edgarprintery.com`. QR stickers made after the change carry the new address; print new stickers or keep the old address working.

## Smart checks (no outside service)

**Smart checks** (owner and managers) studies the business's own records; nothing is sent anywhere.

- **Risk scores** (0–100) for each sales person, store keeper and printer, compared with their own past and the team: fewer returns than usual, more sales on debt than the team, cash kept for days, sales recorded away from the school or with no location, sales entered days late, school calls or SMS that don't match, counts that don't match, cancelled sales; for the store, short surprise or closing counts and cash kept; for the printer, meter mismatches and unusual spoilt sheets. Every point comes with its reason. 30+ is "Watch", 60+ is "High risk".
- **Unusual entries**: a sale with more copies than the school has candidates or far above its usual order, sales far above the seller's usual, sales recorded far from the school, late or night-time entries, meter mismatches, spoilt sheets, issues and expenses far above normal. "Looks fine" hides one for good.
- **Debt prediction**: the chance each school pays within 30 days, from how long it took to pay before, the debt's age, part payments, promises kept or broken and disputes, with a suggested next step.
- Serious unusual entries and anyone who becomes high risk are sent to the owner as notifications (once each).

A score is a reason to check, not proof. Scores get sharper after about 4 weeks of records.

Every limit (days looked at, when a score counts as Watch or High risk, how many times the usual order, distance from the school, days late, night hours, days cash may be held, debt chance levels…) can be changed per branch on **Settings → Smart checks limits**. Leave a box empty, or press **Reset all to defaults**, to go back to the default. Looking at all branches, each branch is checked with its own limits.

## Sessions (like the AWS console)

- Everyone is signed out after **60 minutes with no activity**, and after **12 hours** in any case, then signs in again. Change these on Render with `SESSION_IDLE_MINUTES` and `SESSION_MAX_HOURS` on the backend.
- Two minutes before the end, a box counts down: **Stay signed in** keeps working (idle limit only; the 12-hour limit can't be extended). Open tabs stay in step.
- After signing in again, the person goes back to the page they were on, with a note saying why they were signed out. Visits saved offline stay on the phone and send after signing in.
- **My account → Signed-in devices** shows every phone or computer signed in (device, place, last active), with sign-out per device or all other devices. The owner can sign a worker out everywhere from **Team**. Changing or resetting a password signs out the other devices.

## Several people in a role

Any number of printers, store keepers and sales people can work at once. Each record shows who made it. Only the printer who started a job (or the owner) can post its count. Cash is tracked per store keeper as well as per sales person.

## Forgot password without SMS

Until SMS is switched on, "Forgot your password?" sends the request to the owner's Overview. The owner taps **Create reset code** and passes the 6-digit code on by WhatsApp (one tap), a call or in person. The code works once, within 24 hours. The owner can also create a code from **Team → Edit**. Once Africa's Talking is set up, codes go by SMS automatically instead.

## Integrations

| What | How to switch on |
|---|---|
| **SMS** (school confirmations, owner daily summary) | Create an Africa's Talking account, then set `SMS_PROVIDER=africastalking`, `AT_USERNAME`, `AT_API_KEY`, `AT_SENDER_ID`, `OWNER_PHONE`. In Africa's Talking, point incoming messages to `https://YOUR-DOMAIN/api/webhooks/sms/?token=SMS_WEBHOOK_TOKEN`. |
| **Mobile money** | Ask your payment provider (MTN MoMo / Airtel Money aggregator) to POST each payment to `https://YOUR-DOMAIN/api/webhooks/momo/` with header `X-Webhook-Token: MOMO_WEBHOOK_TOKEN` and JSON `{"transaction_id": "...", "amount": 60000, "payer": "07..."}`. Until then, paste statements on the Fraud checks screen. |
| **Daily summary time** | `SUMMARY_HOUR` / `SUMMARY_MINUTE` (Africa/Kampala time). |

## Project layout

```
backend/
  accounts/        User with role (owner, printer, store, sales)
  printery/
    models.py      Exams, print runs, counts, issues, returns, schools, visits, payments, cash, checks
    services.py    Stock, cash and debt arithmetic, and every fraud check
    views.py       API for each screen, role permissions, webhooks
    tasks.py       School confirmation SMS, owner daily summary
    tests/         End-to-end tests
frontend/
  app/             Screens: owner, print, store, cash, field, debts, login
  lib/outbox.ts    Offline queue for school visits
deploy/nginx.conf  Serves the app and the API on one domain
```
