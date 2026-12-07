# RetailOS user guide

For shop staff and the owner. Each section is one task. What you see depends on your role: an employee doesn't see
reports, settings or cost prices.

## Signing in
- Enter your username and password, or tap **PIN** and enter your 4–6 digit PIN. The till remembers the last
  username.
- After 15 minutes without use you have to sign in again. A bill in progress is kept on the till and comes back
  when you return to the Billing screen.

## Billing (Billing screen)
1. Scan each item's barcode. The cursor is always in the scan box. Scanning the same item again adds one more.
2. No barcode? Press **F2** (or tap Search) and type part of the name or item code.
3. **F4** adds the customer: search by mobile number, or create one. Adding a customer lets them get the invoice on
   WhatsApp and lets offers for members apply.
4. Change a quantity or give a line discount on the line itself. **F8** gives a discount on the whole bill, or applies
   a coupon. Discounts above your limit need an admin to enter their PIN on your screen.
5. Automatic offers apply on their own; the bill shows which offer gave which saving.
6. **F12** to pay. Choose cash, UPI, card or credit note. You can split one bill across several methods; for cash,
   the screen shows the change. UPI and card need the reference number from the payment.
7. After payment the receipt prints, and the WhatsApp invoice is queued if the customer agreed to receive it. Tap
   **Next bill**.

Other things on this screen:
- **F9** holds the bill (for example, while the customer fetches another size). **Held bills** brings it back.
- **Discard bill** clears a bill that hasn't been paid.
- If the payment screen says the connection dropped, press Pay again. The customer is **not** charged twice.
- No internet? Billing still works. WhatsApp messages send when the internet is back.

## Returns (Returns screen)
1. Scan or type the invoice number from the receipt.
2. Choose the items and quantities being returned and the reason.
3. Confirm. A credit note is issued (printable and sent on WhatsApp), and the items go back into stock. The customer
   can spend the credit note as a payment method on a later bill.

Cancelling a whole bill is allowed only on the same day, with a reason and an admin PIN. After that, use a return.

## Products (Products screen)
- **New product**: choose the category, fill in the details, then pick sizes × colours (or the attributes your
  business profile uses). Each variant gets its own item code and barcode automatically.
- **Photos**: add photos from the camera or a file. **Suggest with AI** fills in a description from the photo. Check
  it and change anything that's wrong before saving: nothing is saved until you press Save.
- **Labels**: choose variants and quantities, then Print labels.

## Receiving stock (Receive stock screen, works on a phone)
1. Open RetailOS on your phone (install it from the browser menu: "Add to Home screen").
2. Start a receipt and choose the supplier.
3. Scan items with the camera (or a scanner). Enter the quantity and cost price.
4. Post the receipt. Stock goes up straight away, and labels can be printed for what arrived.

**Stock** screen: look up any item's quantity and movement history. Adjust stock with a reason (damage, loss,
found, sample, correction). Only admins can adjust stock, and every adjustment is in the audit log.

## Stock count (Stock count screen)
1. An admin starts a count for the whole shop or some categories.
2. Each counter opens the count on their phone and scans every item on the shelves. Two people can count at once.
   If the phone loses Wi-Fi, scans are kept on the phone and upload when it reconnects.
3. Sales during the count are allowed; RetailOS adjusts for them.
4. The admin reviews the variance list (item code, name, expected and counted), then approves it. Stock is corrected
   and the count is locked.

## Customers (Customers screen)
- Search by mobile number or name. Each customer shows purchases, credit notes, feedback and consents.
- **Consents**: WhatsApp invoices and promotions are sent only if the customer agreed. Change them when the customer
  asks.
- Customers can register themselves by scanning the shop's QR code. They confirm their mobile number with a one-time
  code and choose their consents.
- **Export** gives a customer their data; **Anonymise** removes their personal details on request (admin).

## Offers and coupons (Offers screen, admin)
- Create an offer: percent off, amount off, buy X get Y, any N for a fixed price, spend X get a discount, or a free
  gift above a bill value, for chosen products or categories,
  with dates. The preview shows what a sample bill would get before you save.
- Coupons: create single codes or a batch, with a usage limit.

## Promotions (Campaigns screen, admin)
1. Choose who gets it (a customer segment). Only customers who agreed to promotions are included.
2. Write the message, or **Draft with AI** and edit it. Add an image if you like.
3. Send now or schedule. The results view shows sent, delivered, read and failed.

## Feedback (Feedback screen)
Customers rate their visit from the link on their invoice. Low ratings appear on the dashboard. Open one, read it,
and mark it handled with a note.

## Reports (Reports screen, owner)
- Sales, stock, GST (by rate and HSN) and performance (offers, discounts, staff) reports. Every report exports to
  Excel, CSV or PDF.
- **Ask a question**: type a question such as "top 10 shirts by sales last month". RetailOS shows how it understood
  the question; check that before trusting the numbers. Save useful questions as reports.

## Settings (admin)
| Tab | What it's for |
| --- | --- |
| Shop | Name, address, GSTIN, invoice footer, time zone |
| Business profile | Categories, attributes, item-code format, tax rates. Export or import a profile |
| Printers | Receipt and label printer address and paper width; test print |
| Integrations | WhatsApp and AI keys (stored encrypted); AI can be switched off |
| Users and roles | Accounts, PINs, roles, discount limits |
| Backups | Last backup, "Back up now", restore (type RESTORE and enter your PIN) |
| Audit log | Who changed what, and when |

## Keyboard shortcuts (Billing screen)
| Key | Action |
| --- | --- |
| F2 | Search for an item |
| F4 | Add or change the customer |
| F8 | Bill discount or coupon |
| F9 | Hold the bill |
| F12 | Pay |
