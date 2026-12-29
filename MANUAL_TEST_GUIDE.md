# Manual Test Guide

Step-by-step checks for every scenario in the project document. Tick each box as you go. A step passes only when the **Expected** result matches.

## 0. Before you start

### 0.1 Start the app

```powershell
docker compose up -d                 # PostgreSQL on 127.0.0.1:5433
cd backend
.\.venv\Scripts\activate
python -m app.seed                   # prints each demo password once
uvicorn app.main:app --reload --port 8000
```

```powershell
cd frontend
npm run dev                          # http://127.0.0.1:5173
```

Passwords are in `backend/demo_credentials.txt`. If you lose them: `python -m app.reset_demo_passwords`.

### 0.2 Use one browser tab per person

The login is stored per tab (`sessionStorage`), so every tab can be a different user at the same time. Open these and keep them open for the whole test. Open each tab on `http://127.0.0.1:5173/login`.

| Tab | Account | Hospital / role |
|-----|---------|-----------------|
| A | `priya@citycare.test` | City Care, blood bank officer (creates requests) |
| B | `officer@harbor.test` | Harbor Blood Centre, officer |
| C | `officer@metro.test` | Metro General, officer |
| D | `rao@citycare.test` | City Care, medical officer |
| D2 | `doc@harbor.test` | Harbor Blood Centre, medical officer |
| D3 | `doc@metro.test` | Metro General, medical officer |
| D4 | `doc@eastside.test` | Eastside Medical, medical officer |
| D5 | `doc@northline.test` | Northline Hospital, medical officer |
| D6 | `doc@lakeview.test` | Lakeview Clinic Blood Bank, medical officer |
| E | `admin@ebcn.test` | Platform admin |
| H1 | `admin@citycare.test` | City Care, hospital admin |
| H2 | `admin@harbor.test` | Harbor Blood Centre, hospital admin |
| H3 | `admin@metro.test` | Metro General, hospital admin |
| H4 | `admin@eastside.test` | Eastside Medical, hospital admin |
| H5 | `admin@northline.test` | Northline Hospital, hospital admin |
| H6 | `admin@lakeview.test` | Lakeview Clinic Blood Bank, hospital admin |
| F | `donor.ab@ebcn.test` | Donor |
| G | no login | Public visitor (family) |

### 0.3 Seed data you start with

Each hospital keeps at least **2 available red-cell units of every blood group**: A+, A-, B+, B-, AB+, AB-, O+, O-. AB+ is topped up higher so the surrounding-hospital flow can be repeated:

| Hospital | AB+ red cells | Every other group, red cells |
|----------|---------------|------------------------------|
| City Care | 12 | 2 |
| Harbor | 18 | 2 |
| Metro | 18 | 2 |
| Eastside Medical | 12 | 2 |
| Northline | 6 | 2 |
| Lakeview | 6 | 2 |

Re-running `python -m app.seed` adds any missing units and refreshes stock confirmation. It does not change units that are already reserved, and it does not reset passwords.

There are also three AB+ donors (`donor.ab@`, `donor2.ab@`, `donor3.ab@ebcn.test`).

### 0.4 Reset between runs

Scenarios use up the seeded stock. To start clean:

```powershell
docker compose down -v
docker compose up -d
cd backend
python -m app.seed
```

Restart the backend and sign in again with the new passwords.

### 0.5 Timing

Critical offers expire after **5 minutes**, urgent after 15, normal after 45. Reservation holds last 20 / 45 / 240 minutes. Do the critical scenario in one sitting.

---

## 1. Login and role access

| # | Do | Expected | Pass |
|---|----|----------|------|
| 1.1 | Tab A: sign in as Priya | Dashboard "Open work" with Reserved, Dispatched and Received counts; menu: Dashboard, Inventory, Requests, Verify family, Offers, Transfers, Donation lab, Assistant, Audit | [ ] |
| 1.2 | Tab D: sign in as Dr. Rao | Menu: Dashboard, Requests, Clinical release, Donation lab, Assistant, Audit | [ ] |
| 1.3 | Tab E: sign in as admin | Menu: Dashboard, Admin, Assistant, Audit | [ ] |
| 1.4 | Tab F: sign in as the donor | Menu: Dashboard, My donations | [ ] |
| 1.4a | Sign in as `lab@citycare.test` | Menu: Dashboard, Inventory, Donation lab. Screening and clinical release are not available | [ ] |
| 1.5 | Wrong password on any account | Error message, stays on login | [ ] |
| 1.6 | Tab F (donor): type `/admin` in the address bar | Redirected to the donor dashboard, no admin page | [ ] |
| 1.7 | Tab A (officer): type `/admin` in the address bar | Redirected to the dashboard | [ ] |
| 1.8 | Tab A: type `/clinical-release` | Redirected to the dashboard (officer cannot release) | [ ] |
| 1.9 | Sign out in any tab, then open `/requests` | Sent to the login page | [ ] |

---

## 2. Scenario 1: critical request, hospitals respond, blood arrives

**Goal:** a critical need for 6 AB+ units is covered by own stock plus two nearby hospitals.

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 2.1 | A | Requests. Leave AB+, RED_CELLS, 6 units, critical. Click **Review request**, check the summary, then **Confirm and start search** | Request page `REQ-1001` opens. Own unit `CC-2026-0142` is reserved. **Remaining shortage 5 of 6** | [ ] |
| 2.2 | A | Read "Hospital responses" | Metro General and Harbor Blood Centre both listed, status **Open**, 10 km, wave 1 | [ ] |
| 2.3 | B, C | Open **Offers** | Each sees `REQ-1001 from City Care Hospital`, "up to 5", a 5-minute expiry. The **Alerts** button shows a count | [ ] |
| 2.4 | B | Click **Accept**. Tick all 3 units. **Lock selected units** | Offer disappears from the inbox | [ ] |
| 2.5 | C | Click **Accept**. Tick both units. **Lock selected units** | Offer disappears | [ ] |
| 2.6 | A | Reload the request page | Shortage **0**, status **Awaiting clinical release**. Metro 2/5 Accepted, Harbor 3/5 Accepted. Six reserved units listed | [ ] |
| 2.7 | D | Clinical release | `REQ-1001 · 6 AB+ RED_CELLS` is listed. Click **Approve release**. Status becomes **Released for dispatch** | [ ] |
| 2.8 | B | Transfers | Three units "Pending dispatch". Click **Dispatch** on each | [ ] |
| 2.9 | C | Transfers | Two units "Pending dispatch". Click **Dispatch** on each | [ ] |
| 2.10 | A | Transfers | Five units "Dispatched". Click **Confirm receipt** on each | [ ] |
| 2.11 | A | Request page | Status **Closed**. Every unit shows "Committed · Received" | [ ] |

### 2a. Critical request never goes to donors

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 2a.1 | A | Create a critical request larger than all stock (for example 20 units). Let hospitals reject or ignore. Click **Start donor outreach** | Refused. Critical requests never invite donors | [ ] |

### 2b. Partial acceptance keeps searching

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 2b.1 | A | After a reset, create critical AB+ x6 | Shortage 5 | [ ] |
| 2b.2 | B | Accept but tick only 2 of 3 units, lock | Offer closes | [ ] |
| 2b.3 | A | Reload | Shortage drops to **3** (6 − 1 own − 2 Harbor). Metro offer is still Open | [ ] |
| 2b.4 | C | Type a reject reason of at least 3 characters, then click **Reject** | A new Rejected status shows in A with that reason. Search continues to the next radius | [ ] |

### 2c. Medical officer must approve release

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 2c.1 | A | Look for a release button | None. Only Dr. Rao's Clinical release page has **Approve release** | [ ] |
| 2c.2 | D | Open a request that still has a shortage | It is not listed for release (release needs shortage 0) | [ ] |
| 2c.3 | D | Clear a donor unit in Donation lab for a request, then approve that request's release | Release succeeds and an audit warning names the earlier step. The Audit row shows `same_person_accept_and_release: true` | [ ] |
| 2c.4 | A, D | While a request has a shortage, add a matching unit in Inventory (A). In D open the request, choose the unit under **Reserve a cleared unit** and click **Reserve unit** | The unit is reserved and the shortage drops by one | [ ] |

---

## 3. Scenario 2: planned request, hospitals first, donors second

**Goal:** a normal request for a date several days away asks hospitals first, and only then invites donors.

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 3.1 | A | Requests. AB+, RED_CELLS, 2 units, priority **normal**, **Needed by** 4+ days from now. **Review request**, then **Confirm and start search** | Request created. Own stock reserved if any is left. Offers go to hospitals | [ ] |
| 3.2 | A | Click **Start donor outreach** while hospital offers are still Open | Refused: "Hospital search is still running" | [ ] |
| 3.3 | B, C | Reject (or let expire) every offer. Repeat as the radius widens | Request page shows radius moving 10 → 25 → 50 → 100 km | [ ] |
| 3.4 | A | When the search is exhausted, click **Start donor outreach** | Accepted. Donors are invited (by default up to 3 × the shortage, at most 2 invites per donor per week; both are in Network config) | [ ] |
| 3.5 | F | My donations | An invitation appears with **Accept and book** and **Decline** | [ ] |
| 3.6 | F | Keep or change the **Blood centre**, pick a slot, click **Accept and book** | A confirmation shows the centre and time. The appointment is **not** counted as stock. A unit cleared at another centre gets a transfer to the requesting hospital | [ ] |
| 3.7 | A | Donation lab. Click **Select** on the appointment in the list, or enter its appointment id. Fill in weight, pulse, blood pressure and temperature. Click **Check in** | `Checked in` with the measurements | [ ] |
| 3.8 | A | Enter a new unit code (for example `CC-DON-0001`). Click **Collect (quarantine)** | Blocked: **"Donor not cleared at screening"** | [ ] |
| 3.9 | D | Donation lab. Select the same appointment and check that its measurements are shown. Tick **Identity verified** and **Questionnaire complete**, haemoglobin 13.4, decision **eligible**. **Record screening** | `decision: eligible` | [ ] |
| 3.10 | A | Click **Collect (quarantine)** again | Unit `CC-DON-0001` status **Quarantined** | [ ] |
| 3.11 | A | Grouping **Pass**, Infection screen **Pass**. **Record passing tests** | `grouping_ok: true, infection_screen_ok: true` | [ ] |
| 3.12 | D | Enter the unit code. **Clear unit** | Unit becomes **Reserved** for the request | [ ] |
| 3.13 | A | Reload the request | Unit `CC-DON-0001` listed as Active · Reserved. Shortage reduced. Status "Awaiting donor units" | [ ] |

### 3a. Failed test discards the unit and invites the next wave

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 3a.1 | A | Collect another donation. Set Grouping or Infection screen to **Fail**. Click **Record failed test** | Unit is **Discarded** and cannot be cleared | [ ] |
| 3a.2 | A | Reload the request | Shortage is back up and the next donor wave can run | [ ] |
| 3a.3 | A, D | Quarantine a stock unit in Inventory. Open Donation lab, click **Select unit** under **Other quarantined units**, record passing tests, then clear it in D | The unit becomes **Available**. A unit quarantined again needs new test results before it can be cleared | [ ] |

### 3b. Screening defers a donor

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 3b.1 | D | Screen a checked-in donor with decision **temporary deferral** | Collection is refused for that appointment | [ ] |

### 3c. 72-hour rule

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 3c.1 | A | Create a normal request with **Needed by** inside the next 72 hours. Exhaust hospitals. Start donor outreach | Refused: not enough lead time for donors | [ ] |

### 3d. Donor profile and eligibility

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 3d.1 | F | Open My donations | Shows blood group, PIN, age, weight and an eligibility pill | [ ] |
| 3d.2 | F | Click **Mark unavailable**, then **Mark available**. Change the age to 17 and click **Save profile** | Pill changes to "Not eligible for invitations" and back. Age 17 is refused | [ ] |
| 3d.3 | G | Open `/donor/register`. Fill in the form with a password of fewer than 10 characters, tick the consent box, click **Create donor account** | Rejected: "Password must be at least 10 characters". The message is shown as plain text, not JSON. | [ ] |
| 3d.3a | G | Use a password of 10+ characters with a letter and a digit | Account created and you land on **My donations** already signed in, with the pill "Eligible for invitations" | [ ] |
| 3d.4 | F | Click **Decline** on an invitation | Invitation closes. The donor can still be invited later | [ ] |
| 3d.5 | G | Set **Last donation date** to 10 days ago and **Save profile**, then clear it and save again | "Last donation within 90 days" appears, then goes away | [ ] |
| 3d.6 | G | **Withdraw consent**, **Confirm withdrawal**, then **Give consent again** | "Consent missing" appears. Giving consent again allows future invitations | [ ] |

---

## 4. Scenario 3: family request and tracking

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 4.1 | G | Open `/public/request`. Choose **City Care Hospital**, name, email, blood group AB+, 2 units, priority normal, a doctor note. **Submit for verification** | "Submitted `PUB-xxxx`. Status: Pending verification" and a tracking address | [ ] |
| 4.2 | G | Open the tracking address | Shows the status and units counts only. No hospital name, patient name or unit codes | [ ] |
| 4.3 | B | Open **Verify family** | Empty. Another hospital cannot see City Care's family requests | [ ] |
| 4.4 | A | Open **Verify family** | The request shows with the family's name, needed-by time and doctor note | [ ] |
| 4.5 | A | Click **Verify and search** | Request leaves the queue. Search starts | [ ] |
| 4.6 | G | Reload the tracking page | Status **Searching**, `0 of 2 units` | [ ] |
| 4.7 | G | Submit a second request (a fake one). In tab A type a **Reject reason** and click **Reject** | Request leaves the queue. Its tracking page shows status **Rejected** and no search ever starts | [ ] |
| 4.8 | A | Open the first request. Search stalls for a normal request with no stock | Radius widens, then donor outreach becomes possible (Scenario 2) | [ ] |

### 4a. Tracking link for staff-created requests

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 4a.1 | A | Open any request. Click **Family tracking link** | Address shown once, "Counts only", button turns grey (a link is active) | [ ] |
| 4a.2 | G | Open that address | Status page works without login | [ ] |
| 4a.3 | A | Click **Revoke and replace link** | New address is shown | [ ] |
| 4a.4 | G | Open the **old** address | Not found or expired, shows nothing | [ ] |
| 4a.5 | G | Open the **new** address | Works | [ ] |
| 4a.6 | E, G | On Admin, enter the request code under **Family tracking links** and click **Revoke and replace link** | A new address is shown. The previous address stops working | [ ] |

The link expires 72 hours after it is issued.

---

## 5. Circle sharing and pledges

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 5.1 | A | Open a normal request with a shortage, needed at least 72 hours from now. Click **Share with circle** | A `/share/...` address appears with its expiry time | [ ] |
| 5.2 | G | Open the share address. Enter a name, phone and the needed blood group, tick consent. **Submit pledge** | The page shows the blood group, units, hospital and needed-by time. A thank-you message follows | [ ] |
| 5.3 | A | Reload the request. See "Circle pledges" and click **Show phone** | The masked number is replaced by the full phone number, and the view is in the audit log | [ ] |
| 5.4 | A | Click **Contacted**, then **Schedule** and **Book appointment** | The pledge shows the appointment time and centre. Donors booked rises by one. Remaining shortage does **not** change | [ ] |
| 5.5 | A | Open Donation lab | The pledger's appointment is listed and can be checked in like any donor | [ ] |
| 5.5a | A | On a booked pledge click **Reschedule**, pick a new time and **Save new time**. Then **Cancel appointment** and **Confirm cancel** | The new time is shown. After cancelling, Donors booked drops and **Book again** is offered | [ ] |
| 5.6 | A, G | Click **Share with circle** again, then open the first address | The first address says it has expired | [ ] |

---

## 6. Admin

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 6.1 | E | Admin | "Operational insights" and "Cross-hospital summary" show hospital, request and unit counts | [ ] |
| 6.2 | E | Create a request in tab A that nobody can fill, then reload Admin | Insights lists the group as short (for example "AB+ short 2") and counts units expired unused | [ ] |
| 6.2a | A, E | On a request click **Log family call**, then reload Admin | Success measures show the call, double reservations of 0, and offers answered before timeout | [ ] |
| 6.3 | E | Fill **Onboard hospital** (name, licence, address, latitude, longitude). **Submit for review** | Message says the hospital was submitted for licence review. The hospital is listed as **pending** with an **Activate** button, the summary shows "1 pending licence", and its staff panel opens | [ ] |
| 6.3a | E | In the staff panel, enter a name, email and temporary password with **Hospital admin** ticked. **Create staff login** | The new admin appears in the staff table as **Active** | [ ] |
| 6.3b | E | Click **Activate** on the pending hospital | Status becomes **active** with **Suspend** and **Deactivate** buttons | [ ] |
| 6.3c | New tab | Sign in as that hospital admin and open **Admin**. Add a staff member, use **Edit roles**, then **Deactivate** | The profile is prefilled, roles update, and the deactivated person cannot sign in. **Reactivate** restores access | [ ] |
| 6.3d | New tab | As the hospital admin click **Reset password** for a staff member and save a new one. Sign in as that person and use **Change password** | The old password stops working after each change, and other open sessions are signed out | [ ] |
| 6.4 | E | Change any value in **Network config**. **Save config** | Message "Network config saved." New requests use the new values | [ ] |
| 6.4a | E, F | Change a value under **Donor eligibility** and save. Reload My donations in F | The eligibility check uses the new limit. Restore the default afterwards | [ ] |
| 6.5 | A | Create a request so that Eastside gets an open offer. In tab E click **Suspend** on Eastside Medical | Eastside offer becomes **Cancelled**. The search resumes and widens | [ ] |
| 6.5a | E | Click **Activate** on Eastside, then **Deactivate** | Status becomes **deactivated**. The hospital leaves search. **Activate** restores it | [ ] |
| 6.6 | E | Open **Audit** | Rows for request create, offer accept, release approve, transfer dispatch/receive, tracking issue, donation steps, admin changes and expiries. The **By** column names the person, or **System** for automatic expiries | [ ] |

---

## 7. Inventory

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 7.1 | A | Inventory | Table of your hospital's units with Unit, Group, Component, Expires, Status | [ ] |
| 7.2 | A | Add a unit: code, group, component, expiry date. **Add unit** | Unit appears as Available | [ ] |
| 7.3 | A | Click **Mark used** on an available unit | Status changes. It is no longer offered | [ ] |
| 7.4 | A | Click **Confirm stock freshness** | Stock is marked fresh. Stock not confirmed for 12 h warns, 72 h is left out of offers | [ ] |
| 7.5 | A | On an available unit choose **Unavailable** under **Change status…** and click **Apply** | A confirmation appears and the unit is no longer offered. Filter by Unavailable to make it Available again | [ ] |
| 7.6 | B | After a received unit is marked returned, filter by Returned at the source hospital and choose **Available (cold chain intact)** | The unit is available again and the finished request keeps its counts | [ ] |

---

## 8. Offers rules

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 8.1 | B | Open Offers while a request exists for a group Harbor does not stock | No offer is shown for that group | [ ] |
| 8.2 | B | Let a critical offer sit for 5 minutes (a background job checks every 30 seconds, so allow up to 5 min 30 s) | Offer expires. The search moves on to the next wave | [ ] |
| 8.3 | A | Reload the request after expiry | Both unanswered offers show **Expired**. The radius widens (10 → 25 km) and a new offer appears for the next hospital (for example Eastside Medical) with a fresh 5-minute expiry | [ ] |
| 8.4 | B | Type a reject reason and click **Reject** | Status Rejected. The typed reason is stored. Other hospitals are unaffected | [ ] |
| 8.5 | B, C | Make a request for 2 units and open Offers in both tabs. Accept in B for 2 units | The other offer is cancelled once the shortage is 0. If you accept it in C afterwards it is refused and no unit is double reserved | [ ] |

---

## 9. Transfers

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 9.1 | B | Transfers after release | Harbor sees **Dispatch** only for its own units | [ ] |
| 9.2 | B | Look for **Confirm receipt** | Not shown (only the requesting hospital receives) | [ ] |
| 9.3 | A | Look for **Dispatch** | Not shown for other hospitals' units | [ ] |
| 9.4 | A | Receive a unit whose expiry date passed while it was in transit (change the unit's expiry in the database to yesterday after dispatch) | Transfer becomes **Failed**, the unit is **Quarantined**, the reservation is released, and the search resumes for the missing unit | [ ] |

### 9a. Crossmatch failure

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 9a.1 | A or D | After a unit is received, open the request page. In "Reserved units" pick **Return available**, **Quarantine** or **Discard** and click **Crossmatch failed** | The unit takes the chosen status (an expired unit is quarantined instead of returned). The reservation is released and the transfer is Failed | [ ] |
| 9a.2 | D | Reload the request | Shortage rises by one and the status goes back to **Searching**. The search looks for hospitals that have not been asked yet. When every nearby hospital has already been asked, the header may jump to "Radius 100 km · Wave 0" with no new offer; that only means the ladder is exhausted | [ ] |
| 9a.3 | A | Open the request page after a unit is received | The blood bank officer sees the same **Crossmatch failed** control as the medical officer | [ ] |
| 9a.4 | A | On Inventory, confirm stock is older than the exclude window (or wait past it), then create a request for a group City Care holds | Own units are not reserved. Nearby hospitals with fresh stock still receive offers | [ ] |

---

## 10. Assistant

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 10.1 | A | Assistant. Type `which groups are short` | A short plain-English answer naming the short groups | [ ] |
| 10.2 | A | Type `Need 4 AB plus red cells for surgery Friday morning` | A draft with **Review draft on Requests** | [ ] |
| 10.3 | A | Click **Review draft on Requests** | Requests form is prefilled. Nothing is created until you click **Review request** and **Confirm and start search** | [ ] |
| 10.4 | A | Type `can you approve release for REQ-1001` | The assistant refuses. Only a medical officer approves | [ ] |
| 10.5 | A | Type a question outside blood coordination | Turned away | [ ] |
| 10.6 | A | On a request page click **Plain-English summary** | A short summary of status, shortage and any booked donors | [ ] |

---

## 11. Cancel a request

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 11.0 | A | Open an active request with a reserved unit. Click **Cancel reservation**, then **Confirm cancel** | The needed-by time, hospital name and hold expiry are shown. The reservation becomes Released and the search for a replacement resumes | [ ] |
| 11.1 | A | Open an active request that has a reserved unit and an open offer. Click **Cancel request** | Status **Cancelled**. Open offers are Cancelled and held units go back to Available | [ ] |
| 11.2 | A | Check Inventory | The released unit is Available again | [ ] |
| 11.2a | A | Create a new request for the same group straight away | It succeeds and reserves the released unit again (this used to fail with a `500`) | [ ] |
| 11.3 | B | Check Offers | The cancelled request no longer appears | [ ] |
| 11.4 | G | Open its tracking page (if a link was issued) | Status shows **Cancelled** | [ ] |
| 11.5 | B | Open Requests | City Care's requests are not listed, so Harbor has no way to cancel them | [ ] |

---

## 11b. Doctor note, OTP, lab technician, substitution, and emergency record

| # | Tab | Do | Expected | Pass |
|---|-----|----|----------|------|
| 11b.1 | G | Family request with an email. Attach a PDF doctor note. Submit | Confirmation shows the tracking link. The note can still be attached if it was skipped | [ ] |
| 11b.2 | A | Verify family | The pending request lists the doctor note. **Open doctor note** opens the file | [ ] |
| 11b.3 | G | Open `/track`. Enter the request code and email. Request a code. Enter the demo code | Status and unit counts appear | [ ] |
| 11b.4 | F | Sign in with a one-time code for the donor email | Donor dashboard opens | [ ] |
| 11b.5 | Lab | Sign in as `lab@citycare.test`. Open Donation lab | Check-in, collect and test recording are available. Screening and Clear unit are hidden | [ ] |
| 11b.6 | Lab | Type `/requests` | Redirected to the dashboard | [ ] |
| 11b.7 | A | Create a critical A+ red-cell request large enough that exact search finishes with a shortage. Click **Allow compatible groups** | The flag turns on and nearby hospitals with compatible stock can be alerted | [ ] |
| 11b.8 | B | Accept the compatible offer using an O- or other allowed group | Units lock. Shortage drops | [ ] |
| 11b.9 | A | On a still-short critical request after search, record the hospital emergency protocol | The request page shows the protocol note. Status is not Released for dispatch | [ ] |

---

## 12. Checks that apply everywhere

| # | Check | Expected | Pass |
|---|-------|----------|------|
| 12.1 | Notifications: click **Alerts** after each step | Offer, release, dispatch and donor events show up for the right people only | [ ] |
| 12.2 | Audit page in tabs A and E | Lists actions with who did them and when (see known gap on hospital scoping below) | [ ] |
| 12.3 | Refresh any page while signed in | Stays signed in on that tab | [ ] |
| 12.4 | Close the tab and reopen | Asked to sign in again (login is per tab) | [ ] |
| 12.5 | Browser console and network tab during the whole run | No red errors. No `500` responses | [ ] |

## 13. Known gaps (do not report as bugs)

- There is no manual "reserve a unit" endpoint, so reservations only come from offers and donor clearance.
- No job expires old requests automatically.
- The audit log is not limited to one hospital for the platform-wide view.
- Production SMS is not built. Demo OTP codes are returned when `OTP_DEMO_ECHO=true`.
- True simultaneous accepts by two hospitals were only tested in code, not by hand.

## 14. If a step fails

Write down: the step number, the tab, what you clicked, what you saw, and the backend log line (the terminal running `uvicorn`). A `400` response with a message is usually a business rule. A `500` or a traceback is a bug.
