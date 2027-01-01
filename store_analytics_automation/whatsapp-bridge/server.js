// Unofficial WhatsApp Web bridge (Baileys) for Store Analytics Automation.
//
// SETUP:  npm install && npm start
// LOGIN:  open http://127.0.0.1:3101/qr  and scan the QR code with the
//         dedicated WhatsApp number (WhatsApp > Linked devices > Link a device).
//         Session persists in ./auth_info (git-ignored; protect it - it IS the login).
//
// ENDPOINTS (optional auth: header x-bridge-token must match BRIDGE_TOKEN env)
//   GET  /status                      -> {connected, number}
//   GET  /qr                          -> PNG QR code (scan to log in / re-login)
//   POST /groups/create  {subject, participants[]} -> {groupId}
//   POST /send-text      {jid, message}
//   POST /send-document  multipart: file=<pdf>, jid=<group/user>, caption=<optional>
//
// WARNING: Baileys automates WhatsApp Web and is NOT the official API; use a
// dedicated test number and obtain IT/legal approval. For production-grade
// compliance use WHATSAPP_MODE=cloud or twilio (individual recipients only).
import express from "express";
import multer from "multer";
import QRCode from "qrcode";
import pino from "pino";
import {
  default as makeWASocket,
  DisconnectReason,
  useMultiFileAuthState,
} from "@whiskeysockets/baileys";

const PORT = process.env.BRIDGE_PORT || 3101;
const HOST = process.env.BRIDGE_HOST || "0.0.0.0";
const TOKEN = process.env.BRIDGE_TOKEN || "";
const upload = multer({ storage: multer.memoryStorage(), limits: { fileSize: 16 * 1024 * 1024 } });

const app = express();
app.use(express.json({ limit: "2mb" }));

let sock = null;
let latestQr = null;
let connected = false;

async function startSocket() {
  const { state, saveCreds } = await useMultiFileAuthState("auth_info");
  sock = makeWASocket({ auth: state, logger: pino({ level: "silent" }), printQRInTerminal: false });
  sock.ev.on("creds.update", saveCreds);
  sock.ev.on("connection.update", ({ connection, lastDisconnect, qr }) => {
    if (qr) latestQr = qr;
    if (connection === "open") { connected = true; latestQr = null; console.log("[bridge] WhatsApp connected"); }
    if (connection === "close") {
      connected = false;
      const code = lastDisconnect?.error?.output?.statusCode;
      const loggedOut = code === DisconnectReason.loggedOut;
      console.log(`[bridge] connection closed (code=${code}, loggedOut=${loggedOut})`);
      if (!loggedOut) setTimeout(startSocket, 3000); // auto-reconnect; if logged out, scan /qr again
    }
  });
}

function guard(req, res, next) {
  if (TOKEN && req.headers["x-bridge-token"] !== TOKEN) {
    return res.status(401).json({ error: "invalid bridge token" });
  }
  next();
}
function requireConn(res) {
  if (!connected || !sock) { res.status(503).json({ error: "WhatsApp not connected - scan QR at GET /qr" }); return false; }
  return true;
}

app.get("/status", guard, (req, res) => {
  res.json({ connected, number: sock?.user?.id || null, hasQr: !!latestQr });
});

app.get("/qr", async (req, res) => {
  if (connected) return res.json({ connected: true, message: "Already logged in" });
  if (!latestQr) return res.status(503).json({ error: "QR not ready yet; retry in a few seconds" });
  const png = await QRCode.toBuffer(latestQr, { margin: 2, width: 420 });
  res.type("png").send(png);
});

app.post("/groups/create", guard, async (req, res) => {
  if (!requireConn(res)) return;
  try {
    const { subject, participants = [] } = req.body || {};
    if (!subject) return res.status(400).json({ error: "subject is required" });
    const clean = participants.map((p) => String(p).replace(/[^0-9]/g, "") + "@s.whatsapp.net");
    const created = await sock.groupCreate(subject, clean);
    res.json({ groupId: created.id, subject });
  } catch (e) { res.status(500).json({ error: String(e?.message || e) }); }
});

app.post("/send-text", guard, async (req, res) => {
  if (!requireConn(res)) return;
  try {
    const { jid, message } = req.body || {};
    if (!jid || !message) return res.status(400).json({ error: "jid and message are required" });
    const out = await sock.sendMessage(jid, { text: message });
    res.json({ ok: true, messageId: out?.key?.id });
  } catch (e) { res.status(500).json({ error: String(e?.message || e) }); }
});

app.post("/send-document", guard, upload.single("file"), async (req, res) => {
  if (!requireConn(res)) return;
  try {
    const { jid, caption = "" } = req.body || {};
    if (!jid || !req.file) return res.status(400).json({ error: "jid and multipart file are required" });
    const out = await sock.sendMessage(jid, {
      document: req.file.buffer,
      fileName: req.file.originalname || "report.pdf",
      mimetype: "application/pdf",
      caption,
    });
    res.json({ ok: true, messageId: out?.key?.id });
  } catch (e) { res.status(500).json({ error: String(e?.message || e) }); }
});

app.listen(PORT, HOST, () => console.log(`[bridge] listening on ${HOST}:${PORT} (QR at /qr)`));
startSocket().catch((e) => console.error("[bridge] startup failed", e));
