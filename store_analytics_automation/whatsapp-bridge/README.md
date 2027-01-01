# WhatsApp Bridge (Baileys) — QR login, groups, PDF delivery

Official WhatsApp APIs (Meta Cloud / Twilio) **cannot post into WhatsApp groups**
and are not activated by scanning a QR code. The workflow in the requirements
(“connect by scanning QR, create a group per store, send each store only its
own PDF”) therefore needs this unofficial WhatsApp-Web bridge, **or** an
official-API redesign where each store receives a 1:1 message.

## Run
```bash
cd whatsapp-bridge
npm install
BRIDGE_TOKEN=choose-a-secret npm start     # token optional locally
# open http://127.0.0.1:3101/qr and scan with the dedicated number:
# WhatsApp app > Settings > Linked devices > Link a device
```
The session is stored in `auth_info/` (git-ignored — treat it like a password).
If the session is logged out, `GET /qr` shows a fresh QR to scan again.

## Wire it up
In the main app’s `.env`:
```
WHATSAPP_MODE=baileys
BAILEYS_URL=http://127.0.0.1:3101
BRIDGE_TOKEN=choose-a-secret
```
Then create each store group (the bridge owner number is added automatically;
include manager numbers in `participants`):
```bash
curl -X POST localhost:8000/whatsapp/groups -H "X-API-Key: $API_TOKEN" \
  -H 'Content-Type: application/json' \
  -d '{"store_id":"S001","participants":["919876543210"]}'
# -> {"store_id":"S001","whatsapp_group_id":"120363...@g.us"}  (saved to store_whatsapp_map)
```
Create the HQ group the same way with `store_id":"HQ"`. The daily scheduler
then sends every store **only its own** PDF to its group, and the company PDF
**only** to HQ.

## Compliance warning
Baileys/WhatsApp-Web automation breaches WhatsApp’s Terms and can get numbers
restricted. Use a dedicated test/SIM number, get IT/legal approval, throttle
volume, and prefer `WHATSAPP_MODE=cloud|twilio` for customer-facing production.
