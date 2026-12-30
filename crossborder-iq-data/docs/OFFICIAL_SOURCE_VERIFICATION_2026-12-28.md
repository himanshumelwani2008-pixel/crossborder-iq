# Official-source verification notes — 28 December 2026

This is a source traceability note for the informational CrossBorder IQ prototype. It is not legal, tax, banking or investment advice.

## RBI trade regulations
- Consolidated FEMA 23(R)/2026-RB, amended through 2 November 2026: https://rbi.org.in/Scripts/BS_FemaNotifications.aspx?Id=13277
- Second Amendment notification: https://rbi.org.in/Scripts/NotificationUser.aspx?Id=13750&Mode=0
- RBI explanatory FAQ: https://www.rbi.org.in/commonman/Upload/English/FAQs/PDFs/FAQSEDF20112026.pdf
- RBI announcement explaining effective date: https://www.rbi.org.in/Scripts/BS_PressReleaseDisplay.aspx?prid=64009

The RBI's consolidated page identifies the original regulations and the September and November 2026 amendments. The November amendment is effective from 1 October 2026. Use the consolidated text and FAQ together; where they conflict, the regulations prevail.

## RBI purpose codes
- Business payment-purpose code source in the included CSV: https://www.rbi.org.in/upload/notification/pdfs/52221.pdf
- Business receipt-purpose code source in the included CSV: https://www.rbi.org.in/upload/notification/pdfs/52220.pdf

The included CSVs are selected use-case subsets, not a complete authoritative purpose-code catalogue. The remitting AD bank must confirm the correct code for the actual remittance purpose.

## GST foreign-currency valuation
- CGST Rules, 2017, Rule 34: https://taxinformation.cbic.gov.in/content-page/explore-rules/1000120/1000001

Rule 34 distinguishes taxable goods (Customs Act section 14 rate notified by CBIC for the time-of-supply date) and taxable services (GAAP-determined rate for the time-of-supply date). Do not substitute the ECB reference rate automatically.

## RBI RSS directory and feed endpoints
- Official RSS directory: https://www.rbi.org.in/Scripts/rss.aspx
- Press releases feed linked by the directory: https://rbi.org.in/pressreleases_rss.xml
- Notifications feed linked by the directory: https://rbi.org.in/notifications_rss.xml

The official directory lists Press Releases and Notifications as RSS feed categories. Feed URLs are confirmed from the links on that directory. Actual HTTP fetch remains to be tested on the user's internet connection with `python scripts/check_live_services.py`.

## FRED API
- Series observations endpoint documentation: https://fred.stlouisfed.org/docs/api/fred/series_observations.html
- API overview and key registration: https://fred.stlouisfed.org/docs/api/fred/overview.html

FRED requires a registered API key. The repository must not contain the key. Configure `FRED_API_KEY` in the private `.env` file.

## Frankfurter / ECB reference rates
- API docs: https://frankfurter.dev/
- Methodology and observation dates: https://frankfurter.dev/methodology/

The application pins the ECB provider for the FX snapshot/history comparison. These are reference rates, not executable bank/provider quotes.
